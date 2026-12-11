import osmnx as ox
import matplotlib.pyplot as plt
import networkx as nx

# Street network for Tübingen (all drivable + walkable ways)
G = ox.graph_from_place("Tübingen, Baden-Württemberg, Germany",
                        network_type="all", retain_all=True)
streets = nx.Graph(G)  # Treat both directions as one street.
streets.remove_edges_from(nx.selfloop_edges(streets))
G = G.subgraph(nx.k_core(streets, k=2).nodes).copy()
G = ox.project_graph(G)
edges = ox.graph_to_gdfs(G, nodes=False)

fig, ax = plt.subplots(figsize=(12, 12), facecolor="#0b0b0d")
ax.set_facecolor("#0b0b0d")
edges.plot(ax=ax, color="white", linewidth=0.15)

ax.set_axis_off()
ax.set_aspect("equal")
plt.subplots_adjust(0, 0, 1, 1)
plt.savefig("tuebingen.png", dpi=900, facecolor=fig.get_facecolor())
