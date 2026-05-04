from uuid import UUID

from ansa_core.models import Edge, ExternalRef, FileRef, Node, NodeRef


def test_node_defaults():
    n = Node(type="paper")
    assert isinstance(n.id, UUID)
    assert n.provenance == "manual"
    assert n.properties == {}


def test_edge_defaults():
    a, b = Node(type="x"), Node(type="y")
    e = Edge(source=a.id, target=b.id, type="cites")
    assert e.source == a.id and e.target == b.id


def test_special_property_types():
    f = FileRef(path="/tmp/x.pdf")
    assert f.kind == "file_ref"
    n = NodeRef(node_id=Node(type="x").id)
    assert n.kind == "node_ref"
    x = ExternalRef(scheme="doi", value="10.1/foo")
    assert x.scheme == "doi"
