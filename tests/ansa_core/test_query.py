def test_filter_by_type_and_property(graph):
    graph.add_node("paper", {"title": "A", "year": 2020})
    graph.add_node("paper", {"title": "B", "year": 2024})
    graph.add_node("paper", {"title": "C", "year": 2018})

    hits = graph.query({"type": "paper", "where": {"year": {"ge": 2020}}})
    titles = sorted(h.properties["title"] for h in hits)
    assert titles == ["A", "B"]


def test_eq_shorthand(graph):
    graph.add_node("paper", {"title": "A", "doi": "10.1/x"})
    graph.add_node("paper", {"title": "B", "doi": "10.1/y"})
    hits = graph.query({"type": "paper", "where": {"doi": "10.1/x"}})
    assert len(hits) == 1 and hits[0].properties["title"] == "A"


def test_outgoing_edge_traversal(graph):
    a = graph.add_node("paper", {"title": "A"})
    b = graph.add_node("paper", {"title": "B", "tag": "target"})
    c = graph.add_node("paper", {"title": "C"})
    graph.add_edge(a.id, b.id, "cites")
    graph.add_edge(c.id, b.id, "cites")  # noqa: F841

    # papers that cite something tagged "target"
    hits = graph.query({
        "type": "paper",
        "outgoing_edges": {
            "type": "cites",
            "to": {"type": "paper", "where": {"tag": "target"}},
        },
    })
    titles = sorted(h.properties["title"] for h in hits)
    assert titles == ["A", "C"]


def test_limit(graph):
    for i in range(5):
        graph.add_node("paper", {"title": f"P{i}"})
    assert len(graph.query({"type": "paper", "limit": 3})) == 3
