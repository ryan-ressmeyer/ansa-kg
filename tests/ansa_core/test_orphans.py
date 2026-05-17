import pytest


def test_find_orphans_incoming(graph):
    # author orphans = author nodes with no incoming authored_by edge.
    paper = graph.add_node("paper", {"title": "P"})
    attached = graph.add_node("author", {"name": "Linked"})
    orphan = graph.add_node("author", {"name": "Loose"})
    graph.add_edge(paper.id, attached.id, "authored_by")

    rows = graph.find_orphans(
        node_type="author", edge_type="authored_by", direction="incoming",
    )
    assert [n.id for n in rows] == [orphan.id]


def test_find_orphans_outgoing(graph):
    # source-side orphans: nodes with no outgoing edge of the given type.
    a = graph.add_node("paper", {"title": "A"})
    b = graph.add_node("paper", {"title": "B"})
    c = graph.add_node("paper", {"title": "C"})
    graph.add_edge(a.id, b.id, "cites")

    rows = graph.find_orphans(
        node_type="paper", edge_type="cites", direction="outgoing",
    )
    ids = {n.id for n in rows}
    assert ids == {b.id, c.id}


def test_find_orphans_other_edge_does_not_count(graph):
    # An edge of a different type doesn't rescue a node from being an orphan.
    paper = graph.add_node("paper", {"title": "P"})
    author = graph.add_node("author", {"name": "X"})
    graph.add_edge(paper.id, author.id, "cites")  # wrong edge type

    rows = graph.find_orphans(
        node_type="author", edge_type="authored_by", direction="incoming",
    )
    assert [n.id for n in rows] == [author.id]


def test_find_orphans_filters_by_node_type(graph):
    paper = graph.add_node("paper", {"title": "P"})
    # Add a non-author node with no edges — should be ignored.
    graph.add_node("note", {"title": "loose note"})
    orphan = graph.add_node("author", {"name": "Loose"})

    rows = graph.find_orphans(
        node_type="author", edge_type="authored_by", direction="incoming",
    )
    assert [n.id for n in rows] == [orphan.id]


def test_find_orphans_bad_direction(graph):
    with pytest.raises(ValueError):
        graph.find_orphans(
            node_type="author", edge_type="authored_by", direction="sideways",
        )


def test_find_orphans_route(graph, client):
    paper = graph.add_node("paper", {"title": "P"})
    attached = graph.add_node("author", {"name": "Linked"})
    orphan = graph.add_node("author", {"name": "Loose"})
    graph.add_edge(paper.id, attached.id, "authored_by")

    rows = client.find_orphans(
        type="author", edge="authored_by", direction="incoming",
    )
    assert len(rows) == 1
    assert rows[0]["id"] == str(orphan.id)


def test_find_orphans_route_bad_direction(client):
    with pytest.raises(Exception) as excinfo:
        client.find_orphans(type="author", edge="authored_by", direction="bogus")
    assert "400" in str(excinfo.value) or "incoming|outgoing" in str(excinfo.value)
