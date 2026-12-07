import networkx as nx
import matplotlib.pyplot as plt

nodes = []
edges = []

nodes.append(('FT_MAC[0]', 'FT', 'NOT_ASSOCIATED', 0, 0))
nodes.append(('PT_MAC[1]', 'PT', 'ASSOCIATED', 36.4294, 0))
edges.append(('FT_MAC[0]', 'PT_MAC[1]', {'power': -83.5213}))
nodes.append(('PT_MAC[2]', 'PT', 'ASSOCIATED', 27.455, 27.455))
edges.append(('FT_MAC[0]', 'PT_MAC[2]', {'power': -84.3518}))
nodes.append(('PT_MAC[3]', 'PT', 'ASSOCIATED', 1.63341e-15, 26.6756))
edges.append(('FT_MAC[0]', 'PT_MAC[3]', {'power': -79.4611}))
nodes.append(('PT_MAC[4]', 'PT', 'ASSOCIATED', -15.3708, 15.3708))
edges.append(('FT_MAC[0]', 'PT_MAC[4]', {'power': -76.7941}))
nodes.append(('PT_MAC[5]', 'PT', 'ASSOCIATED', -30.4435, 3.72825e-15))
edges.append(('FT_MAC[0]', 'PT_MAC[5]', {'power': -81.1825}))
nodes.append(('PT_MAC[6]', 'PT', 'ASSOCIATED', -32.6077, -32.6077))
edges.append(('FT_MAC[0]', 'PT_MAC[6]', {'power': -86.5928}))
nodes.append(('PT_MAC[7]', 'PT', 'ASSOCIATED', -6.5914e-15, -35.8819))
edges.append(('FT_MAC[0]', 'PT_MAC[7]', {'power': -83.324}))
nodes.append(('PT_MAC[8]', 'PT', 'ASSOCIATED', 16.4043, -16.4043))
edges.append(('FT_MAC[0]', 'PT_MAC[8]', {'power': -77.6419}))

graph = nx.Graph()

for name, type, status, x, y in nodes:
    graph.add_node(name, type=type, status=status, position=(x, y))

graph.add_edges_from(edges)

position = {name: (x, y) for name, type, status, x, y in nodes}

plt.figure(figsize=(14, 10))
nx.draw(graph, position, with_labels=True, node_size=2000, edge_color='red', font_size=12, font_weight='bold')

edge_labels = nx.get_edge_attributes(graph, 'power')
edge_labels = {k: f'{v:.1f} dBm' for k, v in edge_labels.items()}

nx.draw_networkx_edge_labels(graph, position, edge_labels, font_size=20)

plt.axis('on')
plt.grid(True)
plt.margins(0.4)

plt.savefig('contrib/dect-nr-ext/dect2020ext_topology_8pts.png', dpi=300, bbox_inches='tight')