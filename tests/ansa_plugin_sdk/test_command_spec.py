"""CommandSpec model roundtrip + validation."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from ansa_plugin_sdk import (
    Arg,
    ArgBind,
    CommandSpec,
    Render,
    Route,
    commands_etag,
)


def test_minimal_spec_validates():
    spec = CommandSpec(
        name="hello",
        route=Route(method="GET", path="/hello"),
    )
    assert spec.group_path == []
    assert spec.args == []
    assert spec.render.info_event == "info"
    assert spec.route.body_defaults == {}


def test_roundtrip_through_json():
    original = CommandSpec(
        name="verify",
        group_path=["paper"],
        help="Verify papers.",
        args=[
            Arg(
                name="paper_id", cli_name="--id",
                bind=ArgBind(target="body", name="ids",
                             transform="singleton_list"),
            ),
            Arg(
                name="dry_run", cli_name="--dry-run", is_flag=True,
                bind=ArgBind(target="body", name="dry_run"),
            ),
        ],
        route=Route(method="POST", path="/papers/verify",
                    body_style="json", response="stream"),
        render=Render(info_template="[{index}] {status}"),
    )
    payload = original.model_dump(mode="json")
    blob = json.dumps(payload, sort_keys=True)
    rebuilt = CommandSpec.model_validate(json.loads(blob))
    assert rebuilt == original


def test_etag_stable_across_equivalent_specs():
    a = CommandSpec(name="x", route=Route(method="GET", path="/x"))
    b = CommandSpec(name="x", route=Route(method="GET", path="/x"))
    assert commands_etag([a]) == commands_etag([b])


def test_etag_changes_on_command_change():
    a = CommandSpec(name="x", route=Route(method="GET", path="/x"))
    b = CommandSpec(name="x", route=Route(method="GET", path="/y"))
    assert commands_etag([a]) != commands_etag([b])


def test_unknown_target_rejected():
    with pytest.raises(ValidationError):
        ArgBind(target="bogus")


def test_args_with_bind_required():
    with pytest.raises(ValidationError):
        Arg(name="x")  # missing bind
