"""The files in ``contracts/``: generated from the code, and never out of date."""

import json
from pathlib import Path
from typing import Any

import pytest

from app import api_contract
from app.cli import build_parser, main
from app.shared.errors import AppError


def test_the_committed_contracts_are_current() -> None:
    """If this fails, the API or an event changed: run
    ``uv run python -m app.cli export-contracts`` and commit the result."""
    assert api_contract.stale_files(api_contract.CONTRACTS_DIR) == []


def test_the_export_writes_the_openapi_and_the_event_schema(tmp_path: Path) -> None:
    written = api_contract.write(tmp_path)

    assert sorted(written) == ["events/knowledge-analysis.schema.json", "openapi.json"]
    openapi = json.loads((tmp_path / "openapi.json").read_text())
    assert "/workspaces/{workspace_id}/chatbots/{chatbot_id}/knowledge/analyze" in openapi["paths"]
    schema = json.loads((tmp_path / "events/knowledge-analysis.schema.json").read_text())
    branches = [schema["$defs"][b["$ref"].split("/")[-1]] for b in schema["oneOf"]]
    names = {branch["properties"]["name"]["const"] for branch in branches}
    assert names == {
        *("started", "fetching", "fetched", "reading", "section", "chunk", "done", "error")
    }


def test_the_output_is_stable_so_diffs_show_only_real_changes() -> None:
    first, second = api_contract.build(), api_contract.build()

    assert first == second
    for text in first.values():
        assert text.endswith("\n")
        assert (
            text
            == json.dumps(json.loads(text), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        )


def test_a_changed_or_missing_file_is_reported(tmp_path: Path) -> None:
    api_contract.write(tmp_path)
    (tmp_path / "openapi.json").write_text("{}\n")
    (tmp_path / "events/knowledge-analysis.schema.json").unlink()

    assert api_contract.stale_files(tmp_path) == [
        "events/knowledge-analysis.schema.json",
        "openapi.json",
    ]


def test_a_file_that_is_not_ours_is_reported_too(tmp_path: Path) -> None:
    api_contract.write(tmp_path)
    (tmp_path / "events/old-feature.schema.json").write_text("{}\n")

    assert api_contract.stale_files(tmp_path) == ["events/old-feature.schema.json"]


def test_writing_removes_what_no_longer_belongs_and_keeps_unix_line_endings(
    tmp_path: Path,
) -> None:
    (tmp_path / "events").mkdir()
    (tmp_path / "events/old-feature.schema.json").write_text("{}\n")

    api_contract.write(tmp_path)

    assert not (tmp_path / "events/old-feature.schema.json").exists()
    assert b"\r" not in (tmp_path / "openapi.json").read_bytes()
    assert api_contract.stale_files(tmp_path) == []


def test_every_operation_has_a_short_stable_id_for_generated_clients() -> None:
    openapi = json.loads(api_contract.build()["openapi.json"])
    ids = [
        operation["operationId"]
        for path in openapi["paths"].values()
        for operation in path.values()
    ]

    assert len(ids) == len(set(ids)), "two operations share an id"
    assert "knowledge-analyze_page" in ids
    assert not [i for i in ids if "/" in i or "workspace_id" in i], "ids must not repeat the path"


def test_the_commands_are_registered_and_check_fails_when_stale(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = build_parser().parse_args(["export-contracts", "--dir", str(tmp_path)])
    assert args.handler is not None

    assert main(["export-contracts", "--dir", str(tmp_path), "--check"]) == 1
    assert "contracts_stale" in capsys.readouterr().err
    assert main(["export-contracts", "--dir", str(tmp_path)]) == 0
    assert main(["export-contracts", "--dir", str(tmp_path), "--check"]) == 0


def test_the_check_error_is_an_app_error() -> None:
    assert issubclass(api_contract.ContractsStaleError, AppError)


# Operations that change something and take no JSON body from the caller. Any other POST, PUT
# or PATCH must declare its body in the contract; a route that reads JSON by hand and is
# missing here fails ``test_every_operation_that_takes_a_body_declares_it``.
WITHOUT_BODY = {
    "auth-logout",
    "auth-revoke_other_sessions",
    "whatsapp-receive_messages",  # Meta's signed payload, read raw and verified by signature
    "knowledge-approve_source",
    "knowledge-discard_draft",
    "chatbots-publish_chatbot",
    "chatbots-restore_version",
    "web-channels-rotate_key",
}

BODIES = {
    "chatbots-create_chatbot": "CreateChatbot",
    "chatbots-save_draft": "ChatbotConfig-Input",  # a response shows ChatbotConfig too
    "knowledge-analyze_page": "AnalyzeBody",
    "knowledge-edit_chunk": "EditChunkBody",
    "web-channels-create_web_channel": "AddWebChannel",
    "web-channels-update_web_channel": "UpdateWebChannel",
    "web-channels-replace_page_rules": "PageRulesBody",
    "workspaces-create_workspace": "CreateWorkspaceRequest",
    "workspaces-update_workspace": "UpdateWorkspace",
    "members-change_role": "ChangeRole",
    "microapps-set_microapp": "SetMicroapp",
    "invitations-invite_member": "InviteMember",
    "invitations-accept_invitation": "AcceptInvitation",
    "widget-create_visitor": "VisitorRequest",
    "widget-send_message": "MessageRequest",
}


def operations() -> dict[str, dict[str, Any]]:
    openapi = json.loads(api_contract.build()["openapi.json"])
    return {
        operation["operationId"]: operation
        for path in openapi["paths"].values()
        for method, operation in path.items()
        if method in {"post", "put", "patch"}
    }


def test_every_operation_that_takes_a_body_declares_it() -> None:
    found = operations()

    undeclared = {name for name, op in found.items() if "requestBody" not in op}

    assert undeclared == WITHOUT_BODY


@pytest.mark.parametrize(("operation_id", "model"), sorted(BODIES.items()))
def test_a_declared_body_is_the_model_the_route_validates(operation_id: str, model: str) -> None:
    openapi = json.loads(api_contract.build()["openapi.json"])
    body = operations()[operation_id]["requestBody"]

    assert body["required"] is True
    assert body["content"]["application/json"]["schema"] == {
        "$ref": f"#/components/schemas/{model}"
    }
    assert openapi["components"]["schemas"][model]["type"] == "object"


def references(node: Any) -> list[str]:
    if isinstance(node, dict):
        found = [node["$ref"]] if isinstance(node.get("$ref"), str) else []
        return found + [ref for value in node.values() for ref in references(value)]
    if isinstance(node, list):
        return [ref for item in node for ref in references(item)]
    return []


def test_every_reference_in_the_contract_resolves() -> None:
    openapi = json.loads(api_contract.build()["openapi.json"])
    schemas = openapi["components"]["schemas"]

    refs = references(openapi)

    assert refs
    for ref in refs:
        assert ref.startswith("#/components/schemas/"), ref  # no "#/$defs/..." left behind
        assert ref.rsplit("/", 1)[1] in schemas, ref


def test_the_nested_models_of_a_body_are_in_the_contract() -> None:
    schemas = json.loads(api_contract.build()["openapi.json"])["components"]["schemas"]

    assert {"ModelSettings", "IdentityPolicy"} <= {n.removesuffix("-Input") for n in schemas}
    assert {"PromptSections", "PromptSections-Input"} & set(schemas)
    assert "prompt" in schemas["ChatbotConfig-Input"]["properties"]


def test_the_served_openapi_is_the_committed_contract() -> None:
    from app.main import create_app

    assert json.loads(api_contract.build()["openapi.json"]) == create_app().openapi()


def test_a_request_schema_requires_only_what_the_route_requires() -> None:
    """A field with a default is optional in a request."""
    schemas = json.loads(api_contract.build()["openapi.json"])["components"]["schemas"]

    assert "required" not in schemas["ChatbotConfig-Input"]  # every field has a default
    assert sorted(schemas["CreateChatbot"]["required"]) == ["config", "name"]
    assert "ChatbotConfig" in schemas  # the response side keeps its own, with the defaults set
