#!/usr/bin/env python3
"""
parse_kpis.py - Extractor completo de KPIs para dect-nr-ext (ns-3)
Empareja exactamente las trazas verificadas de Beacon, Asociación, LBT, HARQ y Datos.
"""

import argparse
import csv
import math
import os
import re
import statistics
from collections import defaultdict, deque

LINE_RE = re.compile(r"^\+?([0-9]+\.?[0-9]*)s\s+-?\d+\s+(.*)$")
DEV_RE = re.compile(r"\b(FT_MAC|PT_MAC|FT_PHY|PT_PHY)\[(\d+)\]")
SFN_RE = re.compile(r"FRAME START \| SFN:\s*(\d+)")

# Mapeo de IDs (decimal y hex)
DEC_LONG_ID_GEN_RE = re.compile(r"Long Radio Device ID\s+(\d+)\s*generated")
HEX_LONG_ID_SET_RE = re.compile(r"Setting Long Radio Device ID:\s*(0x[0-9a-fA-F]+)")
FOUND_PT_DEC_RE = re.compile(r"Found PT with longRdId\s+(\d+)")

# Patrones exactos verificados en dect2020ext.log
CLUSTER_BEACON_TX_RE = re.compile(r"Sending Cluster Beacon")
CLUSTER_BEACON_RX_RE = re.compile(r"Received Cluster Beacon Message")
ASSOC_START_RE = re.compile(r"Association status changed to ASSOCIATION_PREPARING")
ASSOC_DONE_RE = re.compile(r"Association status changed to ASSOCIATED")

LBT_ATTEMPT_RE = re.compile(r"Performing LBT at subslot")
LBT_DEFER_RE = re.compile(r"Deferring random access till the next RACH resources")
HARQ_NACK_RE = re.compile(r"received no ACK, retransmitting")
HARQ_ACK_RE = re.compile(r"ACK verified")

# Flujo de datos exacto: EnqueuePacket() en PT -> Received DATA MAC PDU + Found PT with longRdId en FT
DATA_ENQUEUE_RE = re.compile(r"EnqueuePacket\(\):\s*PT_MAC\[(\d+)\]:\s*Enqueued packet")
DATA_RX_HEADER_RE = re.compile(r"HandleDataPacket\(\):\s*FT_MAC\[\d+\]:\s*Received DATA MAC PDU")


def percentile(data, p):
    if not data:
        return 0.0
    s = sorted(data)
    k = (len(s) - 1) * (p / 100.0)
    f, c = math.floor(k), math.ceil(k)
    return s[int(k)] if f == c else s[f] * (c - k) + s[c] * (k - f)


def main():
    parser = argparse.ArgumentParser(description="Parser de KPIs para dect-nr-ext")
    parser.add_argument("--log", default="dect2020ext.log", help="Ruta al archivo .log")
    parser.add_argument("--nodes", type=int, default=8, help="Número de PTs esperados")
    parser.add_argument("--out-csv", default="kpis_baseline.csv", help="CSV de salida")
    args = parser.parse_args()

    if not os.path.isfile(args.log):
        print(f"[ERROR] No existe el archivo: {args.log}")
        return

    current_sfn = 0
    pending_dec_id = None
    dec_long_to_pt = {}
    pt_ids_seen = set()

    beacon_tx_ms = []
    first_sync_ms = {}
    assoc_start_ms = {}
    assoc_lat_ms = {}

    # Colas FIFO por PT para medir latencia desde EnqueuePacket() hasta Received DATA MAC PDU
    pt_tx_queues = defaultdict(deque)
    tx_count = defaultdict(int)
    rx_count = defaultdict(int)
    e2e_lat_ms = defaultdict(list)

    # Estado para emparejar "Received DATA MAC PDU" con la línea siguiente "Found PT with longRdId X"
    pending_ft_data_rx_ms = None

    lbt_attempts = defaultdict(int)
    lbt_defers = defaultdict(int)
    harq_nacks = defaultdict(int)
    harq_acks = defaultdict(int)

    with open(args.log, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            m = LINE_RE.match(raw.strip())
            if not m:
                continue

            t_ms = float(m.group(1)) * 1000.0
            body = m.group(2)

            sfn_m = SFN_RE.search(body)
            if sfn_m:
                current_sfn = int(sfn_m.group(1))
                continue

            # Capturar Long RD ID decimal generado justo antes de SetLongRadioDeviceId()
            gen_m = DEC_LONG_ID_GEN_RE.search(body)
            if gen_m:
                pending_dec_id = gen_m.group(1)
                continue

            dev_m = DEV_RE.search(body)
            role = dev_m.group(1) if dev_m else None
            dev_idx = int(dev_m.group(2)) if dev_m else -1

            if role == "PT_MAC":
                pt_ids_seen.add(dev_idx)
                if HEX_LONG_ID_SET_RE.search(body) and pending_dec_id is not None:
                    dec_long_to_pt[pending_dec_id] = dev_idx
                    pending_dec_id = None

            # 1. Cluster Beacons y Sincronización
            if role == "FT_MAC" and CLUSTER_BEACON_TX_RE.search(body):
                beacon_tx_ms.append(t_ms)
            elif role == "PT_MAC" and CLUSTER_BEACON_RX_RE.search(body):
                if dev_idx not in first_sync_ms:
                    first_sync_ms[dev_idx] = t_ms

            # 2. Ciclo de Asociación
            if role == "PT_MAC" and ASSOC_START_RE.search(body):
                assoc_start_ms.setdefault(dev_idx, t_ms)
            elif role == "PT_MAC" and ASSOC_DONE_RE.search(body):
                if dev_idx in assoc_start_ms and dev_idx not in assoc_lat_ms:
                    assoc_lat_ms[dev_idx] = t_ms - assoc_start_ms[dev_idx]

            # 3. LBT y HARQ
            if LBT_ATTEMPT_RE.search(body):
                lbt_attempts[dev_idx] += 1
            if LBT_DEFER_RE.search(body):
                lbt_defers[dev_idx] += 1
            if HARQ_NACK_RE.search(body):
                harq_nacks[dev_idx] += 1
            if HARQ_ACK_RE.search(body):
                harq_acks[dev_idx] += 1

            # 4. Generación de paquete de datos en PT
            enq_m = DATA_ENQUEUE_RE.search(body)
            if enq_m:
                pt_id = int(enq_m.group(1))
                tx_count[pt_id] += 1
                pt_tx_queues[pt_id].append(t_ms)
                continue

            # 5. Recepción de paquete de datos en FT (2 líneas consecutivas en HandleDataPacket)
            if DATA_RX_HEADER_RE.search(body):
                pending_ft_data_rx_ms = t_ms
                continue

            if pending_ft_data_rx_ms is not None and role == "FT_MAC":
                found_m = FOUND_PT_DEC_RE.search(body)
                if found_m:
                    dec_id = found_m.group(1)
                    src_pt = dec_long_to_pt.get(dec_id)
                    if src_pt is not None:
                        rx_count[src_pt] += 1
                        # Solo emparejar si hay un paquete pendiente en cola (evita desfase por duplicados HARQ)
                        if pt_tx_queues[src_pt]:
                            t_gen = pt_tx_queues[src_pt].popleft()
                            lat = pending_ft_data_rx_ms - t_gen
                            if lat >= 0:
                                e2e_lat_ms[src_pt].append(lat)
                    pending_ft_data_rx_ms = None
    b_intervals = [beacon_tx_ms[i + 1] - beacon_tx_ms[i] for i in range(len(beacon_tx_ms) - 1)]
    avg_beacon = statistics.mean(b_intervals) if b_intervals else 0.0
    avg_sync = statistics.mean(first_sync_ms.values()) if first_sync_ms else 0.0
    avg_assoc = statistics.mean(assoc_lat_ms.values()) if assoc_lat_ms else 0.0

    all_lats = [x for v in e2e_lat_ms.values() for x in v]
    mean_lat = statistics.mean(all_lats) if all_lats else 0.0
    p999_lat = percentile(all_lats, 99.9)
    max_lat = max(all_lats) if all_lats else 0.0
    jitter = statistics.stdev(all_lats) if len(all_lats) > 1 else 0.0

    tot_tx = sum(tx_count.values())
    tot_rx = sum(rx_count.values())
    unique_rx = sum(len(v) for v in e2e_lat_ms.values())
    pdr = (unique_rx / tot_tx * 100.0) if tot_tx > 0 else 0.0
    

    print("\n================ KPIs BASELINE (dect-nr-ext) ================")
    print(f"Último SFN alcanzado      : {current_sfn}")
    print(f"PTs detectados en log     : {len(pt_ids_seen)} (esperados: {args.nodes})")
    print(f"Periodo Cluster Beacon    : {avg_beacon:.3f} ms (TX: {len(beacon_tx_ms)})")
    print(f"Tiempo medio Sync (T_sync): {avg_sync:.3f} ms ({len(first_sync_ms)} nodos)")
    print(f"Asociaciones OK           : {len(assoc_lat_ms)} (Duración media: {avg_assoc:.3f} ms)")
    print(f"Intentos LBT / Deferrals  : {sum(lbt_attempts.values())} / {sum(lbt_defers.values())}")
    print(f"HARQ ACK / NACK (Retx)    : {sum(harq_acks.values())} / {sum(harq_nacks.values())}")
    print(f"Paquetes Datos TX / RX    : {tot_tx} / {tot_rx} -> PDR: {pdr:.2f}%")
    print(f"Latencia E2E Media        : {mean_lat:.3f} ms")
    print(f"Latencia E2E P99.9        : {p999_lat:.3f} ms")
    print(f"Latencia Peor Caso (D_max): {max_lat:.3f} ms")
    print(f"Jitter (Desv. Estándar)   : {jitter:.3f} ms")
    print("=============================================================")

    # Desglose por PT
    print("\n--- Desglose por Nodo PT ---")
    for pt_id in sorted(pt_ids_seen):
        lats = e2e_lat_ms[pt_id]
        pt_mean = statistics.mean(lats) if lats else 0.0
        pt_max = max(lats) if lats else 0.0
        pt_jit = statistics.stdev(lats) if len(lats) > 1 else 0.0
        print(
            f"PT_MAC[{pt_id}]: TX={tx_count[pt_id]}, RX={rx_count[pt_id]}, "
            f"Lat_media={pt_mean:.3f}ms, D_max={pt_max:.3f}ms, Jitter={pt_jit:.3f}ms, "
            f"HARQ_NACK={harq_nacks[pt_id]}"
        )
    print()

    write_header = not os.path.isfile(args.out_csv)
    with open(args.out_csv, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if write_header:
            w.writerow([
                "pts_detected", "last_sfn", "beacon_period_ms", "avg_sync_ms",
                "assoc_ok", "avg_assoc_ms", "lbt_attempts", "lbt_defers",
                "harq_acks", "harq_nacks", "tot_tx", "tot_rx", "pdr_pct",
                "mean_lat_ms", "p999_lat_ms", "max_lat_ms", "jitter_ms"
            ])
        w.writerow([
            len(pt_ids_seen), current_sfn, f"{avg_beacon:.4f}", f"{avg_sync:.4f}",
            len(assoc_lat_ms), f"{avg_assoc:.4f}", sum(lbt_attempts.values()),
            sum(lbt_defers.values()), sum(harq_acks.values()), sum(harq_nacks.values()),
            tot_tx, tot_rx, f"{pdr:.2f}", f"{mean_lat:.4f}", f"{p999_lat:.4f}",
            f"{max_lat:.4f}", f"{jitter:.4f}"
        ])


if __name__ == "__main__":
    main()