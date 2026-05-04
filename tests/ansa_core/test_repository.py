from ansa_core.models import Edge, Node


def test_node_crud(graph):
    n = graph.add_node("paper", {"title": "Foo"})
    fetched = graph.get_node(n.id)
    assert fetched is not None
    assert fetched.properties["title"] == "Foo"

    n.properties["title"] = "Bar"
    graph.update_node(n)
    assert graph.get_node(n.id).properties["title"] == "Bar"

    assert graph.delete_node(n.id) is True
    assert graph.get_node(n.id) is None


def test_edge_crud_and_neighbors(graph):
    a = graph.add_node("paper", {"title": "A"})
    b = graph.add_node("paper", {"title": "B"})
    e = graph.add_edge(a.id, b.id, "cites")
    assert graph.get_edge(e.id) is not None

    neighbors = graph.neighbors(a.id, edge_type="cites", direction="out")
    assert len(neighbors) == 1
    assert neighbors[0][1].id == b.id


def test_multigraph_allows_duplicate_triples(graph):
    a = graph.add_node("paper", {"title": "A"})
    b = graph.add_node("paper", {"title": "B"})
    e1 = graph.add_edge(a.id, b.id, "cites", {"context": "intro"})
    e2 = graph.add_edge(a.id, b.id, "cites", {"context": "discussion"})
    assert e1.id != e2.id
    assert len(graph.list_edges(source=a.id, target=b.id, type="cites")) == 2


def test_list_nodes_filter_by_type(graph):
    graph.add_node("paper", {"title": "P1"})
    graph.add_node("author", {"name": "X"})
    graph.add_node("paper", {"title": "P2"})
    assert len(graph.list_nodes(type="paper")) == 2
    assert len(graph.list_nodes(type="author")) == 1
