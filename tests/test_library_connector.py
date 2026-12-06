"""Connector confirmation requires exact bytes, stable IDs and current inputs."""
import base64
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from paper_studio.bootstrap.workspace import digest, encoded
from paper_studio.references import library_connector as connector, library_publish as publisher
from paper_studio.security.policy import StudioError


def version(root, name, changed=False):
    path = root / "versions" / name
    path.mkdir(parents=True)
    files = {"START_HERE.md": "# 论文导航\n", "catalog.json": "{}\n",
             "cards.jsonl": '{"card":"one"}\n' if not changed else '{"card":"one"}\n{"card":"two"}\n',
             "GAPS.md": "# 尚需查证\n"}
    for key, raw in files.items():
        (path / key).write_text(raw, encoding="utf-8")
    manifest = {"schema": publisher.MANIFEST_SCHEMA, "project_id": "test-project", "version": name,
                "project_revision": "source-r01",
                "files": [{"path": key, "bytes": len(raw.encode()), "sha256": digest(raw.encode())}
                          for key, raw in sorted(files.items())]}
    (path / "manifest.json").write_bytes(encoded(manifest))
    (root / "CURRENT.json").write_bytes(encoded({
        "schema": "paper-studio.literature-library-current.v1", "project_id": "test-project",
        "version": name, "manifest_sha256": digest((path / "manifest.json").read_bytes())}))
    return path


@pytest.fixture
def fixture(tmp_path):
    scope = {"schema": "paper-studio.literature-scope.v1", "project_id": "test-project",
             "project_revision": "source-r01", "zotero_collection_keys": ["COLL0001"], "drive_folder_ids": []}
    root = version(tmp_path / "knowledge", "v-" + "a" * 16)
    state = tmp_path / "private"
    plan = connector.connector_plan(scope, root, state_root=state, folder_id="references-folder")
    return scope, root, state, plan


def readback(plan, files, *, base64_body=True, prefix="remote"):
    rows, names = [], {}
    for index, item in enumerate(files):
        identity = item.get("existing_file_id") or prefix + "-" + item["sha256"][:16] + digest(item["path"].encode())[:8]
        raw = Path(item["local_path"]).read_bytes()
        row = {"path": item["path"], "metadata": {
            "id": identity, "name": item["name"], "mimeType": item["mime_type"],
            "parents": [plan["references_folder_id"]], "trashed": False, "size": str(len(raw)),
            "sha256Checksum": digest(raw)}}
        row["content_base64" if base64_body else "content_utf8"] = (
            base64.b64encode(raw).decode() if base64_body else raw.decode())
        rows.append(row)
        names[item["name"]] = [identity]
    return {"schema": connector.READBACK_SCHEMA, "plan_id": plan["plan_id"], "nonce": plan["nonce"],
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "folder": {"id": plan["references_folder_id"], "mimeType": "application/vnd.google-apps.folder",
                       "trashed": False}, "name_matches": names, "files": rows}


def complete(state, plan):
    members = readback(plan, plan["files"])
    entries = connector.connector_render(state_root=state, receipt=members)
    reply = readback(plan, entries["files"], prefix="navigation")
    reply["files"].extend(members["files"])
    reply["name_matches"].update(members["name_matches"])
    return connector.connector_confirm(state_root=state, receipt=reply), reply


def test_plan_resume_render_and_confirm_bind_the_exact_bytes(fixture):
    scope, root, state, plan = fixture
    assert plan == connector.connector_plan(scope, root, state_root=state, folder_id="references-folder")
    receipt, reply = complete(state, plan)
    assert receipt["status"] == "synced" and receipt["sync_complete"] and receipt["published_current"]
    assert receipt["bytes_readback_verified"] and not receipt["chatgpt_read_verified"]
    assert receipt["transport"] == "codex_drive_connector"
    assert len(receipt["files"]) == 5 and receipt["stable_entry_file_id"] != receipt["entry_file_id"]
    repeated = connector.connector_confirm(state_root=state, receipt=reply)
    assert repeated["entry_file_id"] == receipt["entry_file_id"]


@pytest.mark.parametrize("mutation", ["nonce", "parent", "body", "base64", "checksum", "duplicate_name", "duplicate_id"])
def test_bad_connector_observations_cannot_advance_shared_version(fixture, mutation):
    scope, root, state, plan = fixture
    receipt = readback(plan, plan["files"])
    row = receipt["files"][0]
    if mutation == "nonce":
        receipt["nonce"] = "different"
    elif mutation == "parent":
        row["metadata"]["parents"] = ["other-folder"]
    elif mutation == "body":
        row["content_base64"] = base64.b64encode(b"changed").decode()
    elif mutation == "base64":
        row["content_base64"] = "not base64 !"
    elif mutation == "checksum":
        row["metadata"]["sha256Checksum"] = "0" * 64
    elif mutation == "duplicate_name":
        receipt["name_matches"][row["metadata"]["name"]].append("other-duplicate")
    else:
        receipt["files"][1]["metadata"]["id"] = row["metadata"]["id"]
    with pytest.raises(StudioError):
        connector.connector_render(state_root=state, receipt=receipt)
    assert not (state / "current-published.json").exists()


def test_text_and_base64_forms_must_match_and_order_can_change(fixture):
    scope, root, state, plan = fixture
    reply = readback(plan, plan["files"], base64_body=False)
    first = connector.connector_render(state_root=state, receipt=reply)
    reply["files"].reverse()
    second = connector.connector_render(state_root=state, receipt=reply)
    assert first == second
    reply["files"][0]["content_base64"] = base64.b64encode(b"different").decode()
    with pytest.raises(StudioError):
        connector.connector_render(state_root=state, receipt=reply)


def test_changed_local_current_cannot_confirm_and_prior_publication_is_retained(fixture):
    scope, root, state, plan = fixture
    first, _ = complete(state, plan)
    old_pointer = (state / "current-published.json").read_bytes()
    newer = version(root.parent.parent, "v-" + "b" * 16, changed=True)
    plan2 = connector.connector_plan(scope, newer, state_root=state, folder_id="references-folder")
    members = readback(plan2, plan2["files"])
    entries = connector.connector_render(state_root=state, receipt=members)
    full = readback(plan2, entries["files"], prefix="new-navigation")
    full["files"].extend(members["files"])
    full["name_matches"].update(members["name_matches"])
    (newer.parent.parent / "CURRENT.json").write_text("{}")
    with pytest.raises(StudioError):
        connector.connector_confirm(state_root=state, receipt=full)
    assert (state / "current-published.json").read_bytes() == old_pointer
    assert (state / "connector-publications" / (plan["plan_id"] + ".json")).exists()


def test_extension_keeps_stable_id_and_old_immutable_entry(fixture):
    scope, root, state, plan = fixture
    first, _ = complete(state, plan)
    newer = version(root.parent.parent, "v-" + "b" * 16, changed=True)
    plan2 = connector.connector_plan(scope, newer, state_root=state, folder_id="references-folder")
    assert plan2["previous_stable_file_id"] == first["stable_entry_file_id"]
    second, _ = complete(state, plan2)
    assert second["stable_entry_file_id"] == first["stable_entry_file_id"]
    assert second["entry_file_id"] != first["entry_file_id"] or second["manifest_sha256"] != first["manifest_sha256"]
    archived = json.loads((state / "connector-publications" / (plan["plan_id"] + ".json")).read_text())
    assert archived["entry_url"] == first["entry_url"]
