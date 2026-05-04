from ansa_core.models import Node
from ansa_core.types import TypeRegistry, parse_type_def


def _paper_def():
    return parse_type_def(
        {
            "type": "paper",
            "fields": {
                "title": {"type": "string", "required": True},
                "year": {"type": "integer", "required": False},
            },
            "completeness": {"weight": {"title": 0.5, "year": 0.5}},
        },
        kind="node",
    )


def test_untyped_node_passes():
    reg = TypeRegistry()
    result = reg.validate_node(Node(type="random_thing", properties={"foo": 1}))
    assert result.ok and not result.errors


def test_required_field_missing_is_hard_error():
    reg = TypeRegistry()
    reg.register(_paper_def())
    result = reg.validate_node(Node(type="paper", properties={"year": 2020}))
    assert not result.ok
    assert any("title" in e for e in result.errors)


def test_optional_missing_is_warning_with_completeness():
    reg = TypeRegistry()
    reg.register(_paper_def())
    result = reg.validate_node(Node(type="paper", properties={"title": "Foo"}))
    assert result.ok
    assert any("year" in w for w in result.warnings)
    assert 0 < result.completeness < 1


def test_full_completeness():
    reg = TypeRegistry()
    reg.register(_paper_def())
    result = reg.validate_node(
        Node(type="paper", properties={"title": "Foo", "year": 2020})
    )
    assert result.ok
    assert result.completeness == 1.0
