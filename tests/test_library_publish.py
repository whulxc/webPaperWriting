"""Immutable knowledge publication uses the real Publisher against fixture IO."""
from copy import deepcopy
import email.parser
import hashlib
import io
import json
import re
from urllib.parse import parse_qs, urlsplit

import pytest

from paper_studio.bootstrap.workspace import digest, encoded
from paper_studio.drive import publisher, source_sync
from paper_studio.references import library_publish as publish
from paper_studio.security.policy import StudioError


class FixtureResponse:
    def __init__(self, url, body, status=200):
        self.url, self.status, self.headers = url, status, {}
        self.body = io.BytesIO(body)

    def geturl(self):
        return self.url

    def read(self, length):
        return self.body.read(length)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.body.close()


class FixtureProtocol:
    """The real Publisher sends bytes through this small urllib endpoint."""
    def __init__(self):
        self.files = {}

    def metadata(self, identity):
        metadata, raw = self.files[identity]
        return {"id": identity, **metadata, "size": str(len(raw)),
                "md5Checksum": hashlib.md5(raw).hexdigest(), "sha256Checksum": digest(raw),
                "webViewLink": "https://drive.google.com/file/d/" + identity,
                "permissions": [{"type": "user", "role": "owner"}]}

    def open(self, request, timeout):
        assert urlsplit(request.full_url).netloc == "www.googleapis.com" and timeout == 90
        if request.get_method() == "POST":
            assert "uploadType=multipart" in request.full_url
            header = request.get_header("Content-type")
            parsed = email.parser.BytesParser().parsebytes(
                ("Content-Type: " + header + "\r\nMIME-Version: 1.0\r\n\r\n").encode() + request.data)
            parts = parsed.get_payload()
            metadata, raw = json.loads(parts[0].get_payload(decode=True)), parts[1].get_payload(decode=True)
            identity = "file" + str(len(self.files) + 1)
            self.files[identity] = (metadata, raw)
            return FixtureResponse(request.full_url, json.dumps({"id": identity}).encode(), 201)
        assert request.get_method() == "GET"
        identity = urlsplit(request.full_url).path.rsplit("/", 1)[1]
        return FixtureResponse(request.full_url, json.dumps(self.metadata(identity)).encode())


class FixtureCloud:
    def __init__(self):
        self.objects = {"03-projects": {
            "id": "03-projects", "name": "Projects", "mimeType": "application/vnd.google-apps.folder",
            "permissions": [{"type": "user", "role": "owner"}],
            "capabilities": {"canAddChildren": True, "canEdit": True},
        }}
        self.protocol = FixtureProtocol()
        self.transport = publisher.Drive.__new__(publisher.Drive)
        self.transport.auth = {"access_token": "synthetic-fixture"}
        self.transport.opener = self.protocol
        self.transport.last_upload_receipt = None
        self.uploads, self.posts = [], []
        self.fail_upload, self.unknown_before_create = None, False

    def private(self, identity):
        if identity not in self.objects:
            raise StudioError("DRIVE_HTTP_ERROR", "Fixture file is absent", http_status=404)
        metadata = deepcopy(self.objects[identity])
        assert metadata["permissions"] == [{"type": "user", "role": "owner"}]
        return metadata

    def request(self, method, path, body=None):
        assert method == "GET"
        parsed = urlsplit(path)
        if parsed.path != "drive/v3/files":
            return self.private(parsed.path.rsplit("/", 1)[1])
        query = parse_qs(parsed.query)
        selection = query["q"][0]
        parent = re.search(r"'([^']+)' in parents", selection).group(1)
        name = re.search(r"(?:^| and )name='([^']+)'", selection)
        properties = re.findall(r"appProperties has \{ key='([^']+)' and value='([^']+)' \}", selection)
        files = []
        for item in self.objects.values():
            if item.get("parents") != [parent] or name and item["name"] != name.group(1):
                continue
            if "mimeType=" in selection and item["mimeType"] != "application/vnd.google-apps.folder":
                continue
            if any(item.get("appProperties", {}).get(key) != value for key, value in properties):
                continue
            files.append({"id": item["id"], "name": item["name"]})
        return {"files": files, "incompleteSearch": False}

    def upload(self, path, name, parent, **kwargs):
        self.uploads.append(name)
        if self.fail_upload == name and self.unknown_before_create:
            raise StudioError("DRIVE_INTERRUPTED", "Synthetic creation outcome is unknown")
        result = self.transport.upload(path, name, parent, **kwargs)
        self.objects[result["id"]] = self.protocol.metadata(result["id"])
        if self.fail_upload == name:
            raise StudioError("DRIVE_INTERRUPTED", "Synthetic upload response was lost")
        return result


class KnowledgeCloud(FixtureCloud):
    def __init__(self):
        super().__init__()
        self.readbacks = []
        self.corrupt_readback = False
        self.fail_readback = False
        self.patches = []
        self.lose_patch_response = False
        self.reject_patch = False
        self.missing_etag = False
        for identity, parent, role, name in (
            ("project-folder", "03-projects", "project", "Fixture project"),
            ("references-folder", "project-folder", "References", "References"),
        ):
            self.objects[identity] = {
                "id": identity, "name": name, "parents": [parent],
                "mimeType": "application/vnd.google-apps.folder",
                "permissions": [{"type": "user", "role": "owner"}],
                "capabilities": {"canAddChildren": True, "canEdit": True},
                "appProperties": source_sync.tags({"project_id": "library-test"}, role),
            }

    def exchange(self, method, url, payload=None, headers=None, allowed=()):
        identity = urlsplit(url).path.rsplit("/", 1)[1]
        if method == "PATCH":
            assert "uploadType=multipart" in url
            assert headers["If-Match"] == '"' + digest(self.protocol.files[identity][1]) + '"'
            self.patches.append(identity)
            if self.reject_patch:
                raise StudioError("DRIVE_HTTP_ERROR", "Synthetic precondition failed", http_status=412)
            message = email.parser.BytesParser().parsebytes(
                ("Content-Type: " + headers["Content-Type"] + "\r\nMIME-Version: 1.0\r\n\r\n").encode() + payload)
            parts = message.get_payload()
            update = json.loads(parts[0].get_payload(decode=True))
            raw = parts[1].get_payload(decode=True)
            previous, _ = self.protocol.files[identity]
            self.protocol.files[identity] = ({**previous, **update}, raw)
            self.objects[identity] = self.protocol.metadata(identity)
            if self.lose_patch_response:
                raise StudioError("DRIVE_INTERRUPTED", "Synthetic successful PATCH response lost")
            return 200, {}, json.dumps({"id": identity}).encode()
        assert method == "GET" and payload is None
        if not headers or "Range" not in headers:
            meta = {**self.private(identity), "capabilities": {"canEdit": True}, "trashed": False}
            etag = {} if self.missing_etag else {"ETag": '"' + digest(self.protocol.files[identity][1]) + '"'}
            return 200, etag, json.dumps(meta).encode()
        self.readbacks.append(identity)
        if self.fail_readback:
            raise StudioError("DRIVE_INTERRUPTED", "Synthetic readback failed")
        raw = self.protocol.files[identity][1]
        match = re.fullmatch(r"bytes=(\d+)-(\d+)", headers["Range"])
        start, end = map(int, match.groups())
        chunk = raw[start:end + 1]
        if self.corrupt_readback:
            chunk = bytes([chunk[0] ^ 1]) + chunk[1:]
        return 206, {"Content-Range": f"bytes {start}-{end}/{len(raw)}"}, chunk


def version(root, name="v-" + "a" * 16, *, changed=False):
    path = root / "versions" / name
    path.mkdir(parents=True)
    content = {
        "START_HERE.md": b"# Knowledge\n",
        "catalog.json": encoded({"papers": ["P1", "P2"] if changed else ["P1"]}),
        "cards.jsonl": b'{"card_id":"C1","claim":"fixture"}\n',
        "GAPS.md": b"# Pending source verification\n",
    }
    for relative, raw in content.items():
        (path / relative).write_bytes(raw)
    manifest = {
        "schema": publish.MANIFEST_SCHEMA, "project_id": "library-test",
        "project_revision": "revision-1", "version": name, "content_sha256": name[2:] * 4,
        "files": [{"path": key, "bytes": len(raw), "sha256": digest(raw)}
                  for key, raw in sorted(content.items())],
    }
    (path / "manifest.json").write_bytes(encoded(manifest))
    return path


@pytest.fixture
def setup(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    cfg = {
        "project_id": "library-test", "project_root": str(project),
        "state_root": str(tmp_path / "connection-state"), "writable_roots": ["reviews"],
        "readonly_roots": [], "drive_oauth_file": "unused-fixture",
        "drive_source_sync": {
            "enabled": True, "root_folder_id": "03-projects", "project_folder_id": "project-folder",
            "project_name": "Fixture project", "include": ["references"],
            "reviews_dir": "reviews",
        },
    }
    scope = {"schema": "paper-studio.literature-scope.v1", "project_id": cfg["project_id"],
             "project_revision": "revision-1", "zotero_collection_keys": ["COLL0001"],
             "drive_folder_ids": []}
    monkeypatch.setattr(publish, "load_config", lambda path: cfg)
    cloud = KnowledgeCloud()
    local_version = version(tmp_path / "knowledge")
    state = tmp_path / "private"
    def run(selected_version=local_version, **extra):
        return publish.publish_library("fixture-config", scope, selected_version,
                                       state_root=state, authorized=True, drive=cloud, **extra)
    return cfg, scope, cloud, local_version, state, run


def test_first_publish_reads_back_every_member_and_replay_has_no_uploads(setup):
    cfg, scope, cloud, path, state, run = setup
    before = {file.name: file.read_bytes() for file in path.iterdir()}
    first = run()
    assert first["sync_complete"] and first["status"] == "synced"
    assert first["bytes_readback_verified"] and not first["chatgpt_read_verified"]
    assert len(first["files"]) == 5 and len(cloud.uploads) == 7 and len(cloud.readbacks) == 7
    assert first["entry_file_id"] and first["entry_url"].startswith("https://")
    remote_entry = cloud.protocol.files[first["entry_file_id"]][1].decode()
    assert all(item["id"] in remote_entry for item in first["files"])
    assert all(item["bytes_readback_verified"] for item in first["files"])
    count = len(cloud.uploads)
    second = run()
    assert second["entry_file_id"] == first["entry_file_id"] and len(cloud.uploads) == count
    assert len(cloud.readbacks) == 14
    assert first["stable_entry_file_id"] == second["stable_entry_file_id"]
    assert before == {file.name: file.read_bytes() for file in path.iterdir()}
    assert cloud.posts == []


def test_second_version_reuses_identical_objects_and_preserves_old_version(setup):
    cfg, scope, cloud, path, state, run = setup
    first = run()
    original = deepcopy(cloud.objects)
    new_path = version(path.parent.parent, "v-" + "b" * 16, changed=True)
    (path.parent.parent / "CURRENT.json").write_bytes(encoded({
        "schema": "paper-studio.literature-library-current.v1", "project_id": scope["project_id"],
        "version": new_path.name, "manifest_sha256": digest((new_path / "manifest.json").read_bytes()),
    }))
    second = run(new_path)
    assert second["version"] != first["version"] and second["entry_file_id"] != first["entry_file_id"]
    assert len(cloud.uploads) == 10
    assert all(cloud.objects[key] == value for key, value in original.items() if key != first["stable_entry_file_id"])
    assert second["stable_entry_file_id"] == first["stable_entry_file_id"]
    assert cloud.patches == [first["stable_entry_file_id"]]
    assert second["published_current"]
    published = (state / "current-published.json").read_bytes()
    old_replay = run(path)
    assert old_replay["sync_complete"] and not old_replay["published_current"]
    assert (state / "current-published.json").read_bytes() == published


def test_missing_disabled_or_unapproved_drive_keeps_local_version(setup):
    cfg, scope, cloud, path, state, run = setup
    result = publish.publish_library(None, scope, path, state_root=state)
    assert result["status"] == "drive_not_configured" and not state.exists()
    result = publish.publish_library("fixture-config", scope, path, state_root=state, drive=cloud)
    assert result["status"] == "publication_authorization_required" and not state.exists()
    cfg["drive_source_sync"]["enabled"] = False
    assert run()["status"] == "drive_sync_disabled"
    assert cloud.uploads == [] and cloud.posts == [] and path.is_dir()


def test_changed_source_or_wrong_project_is_rejected_before_upload(setup):
    cfg, scope, cloud, path, state, run = setup
    (path / "cards.jsonl").write_text('{"untracked":"change"}')
    with pytest.raises(StudioError, match="immutable"):
        run()
    assert cloud.uploads == []
    other = {**scope, "project_id": "other-project"}
    with pytest.raises(StudioError, match="another project"):
        publish.publish_library("fixture-config", other, path, state_root=state, authorized=True, drive=cloud)


def test_wrong_references_role_is_rejected(setup):
    cfg, scope, cloud, path, state, run = setup
    cloud.objects["references-folder"]["appProperties"]["project_id"] = "other-project"
    with pytest.raises(StudioError) as error:
        run()
    assert error.value.code == "DRIVE_REFERENCES_FOLDER_REQUIRED" and cloud.uploads == []
    receipt = json.loads((state / (path.name + ".json")).read_text())
    assert not receipt["sync_complete"] and receipt["status"] == "partial_publication_retained"


def test_lost_upload_response_recovers_same_file_without_duplicate_upload(setup):
    cfg, scope, cloud, path, state, run = setup
    manifest = json.loads((path / "manifest.json").read_text())
    row = next(row for row in manifest["files"] if row["path"] == "GAPS.md")
    cloud.fail_upload = publish._object_name("GAPS.md", row)
    with pytest.raises(StudioError):
        run()
    assert not (state / "current-published.json").exists()
    failed_name = cloud.fail_upload
    cloud.fail_upload = None
    result = run()
    assert result["sync_complete"] and cloud.uploads.count(failed_name) == 1
    assert result["error_history"] and "error" not in result


def test_unknown_upload_without_object_cannot_be_retried_as_new(setup):
    cfg, scope, cloud, path, state, run = setup
    manifest = json.loads((path / "manifest.json").read_text())
    row = next(row for row in manifest["files"] if row["path"] == "GAPS.md")
    cloud.fail_upload = publish._object_name("GAPS.md", row)
    cloud.unknown_before_create = True
    with pytest.raises(StudioError):
        run()
    cloud.fail_upload = None
    with pytest.raises(StudioError) as error:
        run()
    assert error.value.code == "DRIVE_RECOVERY_UNCERTAIN" and len(cloud.uploads) == 1


@pytest.mark.parametrize("corrupt", [False, True])
def test_remote_bytes_must_read_back_and_failure_is_recoverable(setup, corrupt):
    cfg, scope, cloud, path, state, run = setup
    cloud.corrupt_readback = corrupt
    cloud.fail_readback = not corrupt
    with pytest.raises(StudioError):
        run()
    receipt = json.loads((state / (path.name + ".json")).read_text())
    assert not receipt["sync_complete"] and not (state / "current-published.json").exists()
    count = len(cloud.uploads)
    cloud.corrupt_readback = cloud.fail_readback = False
    assert run()["sync_complete"] and len(cloud.uploads) == count + 6


def test_same_private_state_cannot_be_rebound_to_other_cloud_project(setup):
    cfg, scope, cloud, path, state, run = setup
    run()
    cfg["drive_source_sync"]["root_folder_id"] = "some-other-root"
    with pytest.raises(StudioError, match="another project"):
        run()


def test_manifest_cannot_publish_private_caches_or_fulltexts(setup):
    cfg, scope, cloud, path, state, run = setup
    raw = b"private cached fulltext"
    (path / "private-cache.txt").write_bytes(raw)
    manifest = json.loads((path / "manifest.json").read_text())
    manifest["files"].append({"path": "private-cache.txt", "bytes": len(raw), "sha256": digest(raw)})
    (path / "manifest.json").write_bytes(encoded(manifest))
    with pytest.raises(StudioError) as error:
        run()
    assert error.value.code == "LIBRARY_MEMBER_DENIED" and not cloud.uploads


def test_project_byte_budget_is_checked_before_upload(setup):
    cfg, scope, cloud, path, state, run = setup
    cfg["drive_source_sync"]["max_file_bytes"] = 1
    with pytest.raises(StudioError) as error:
        run()
    assert error.value.code == "INPUT_LIMIT" and not cloud.uploads


def test_code_revision_change_can_reuse_identical_knowledge_version(setup):
    cfg, scope, cloud, path, state, run = setup
    first = run()
    scope["project_revision"] = "revision-2"
    repeated = run()
    assert repeated["version"] == first["version"] and repeated["sync_complete"]
    assert repeated["project_revision"] == "revision-1"
    assert len(cloud.uploads) == 7


@pytest.mark.parametrize("lost_response", [False, True])
def test_stable_navigation_uses_one_id_and_conditional_verified_update(setup, lost_response):
    cfg, scope, cloud, path, state, run = setup
    first = run()
    next_path = version(path.parent.parent, "v-" + "c" * 16, changed=True)
    (path.parent.parent / "CURRENT.json").write_bytes(encoded({
        "schema": "paper-studio.literature-library-current.v1", "project_id": scope["project_id"],
        "version": next_path.name, "manifest_sha256": digest((next_path / "manifest.json").read_bytes()),
    }))
    cloud.lose_patch_response = lost_response
    second = run(next_path)
    assert second["sync_complete"] and second["stable_navigation_bytes_verified"]
    assert first["stable_entry_file_id"] == second["stable_entry_file_id"]
    assert cloud.patches == [first["stable_entry_file_id"]]
    assert second["stable_version"] == next_path.name
    raw = cloud.protocol.files[first["stable_entry_file_id"]][1]
    assert second["manifest_sha256"].encode() in raw and second["entry_url"].encode() in raw
    count = len(cloud.uploads)
    assert run(next_path)["stable_entry_url"] == second["stable_entry_url"]
    assert len(cloud.uploads) == count and len(cloud.patches) == 1


@pytest.mark.parametrize("reason", ["etag", "precondition"])
def test_navigation_failure_keeps_the_previous_shared_version(setup, reason):
    cfg, scope, cloud, path, state, run = setup
    first = run()
    previous = (state / "current-published.json").read_bytes()
    next_path = version(path.parent.parent, "v-" + "c" * 16, changed=True)
    (path.parent.parent / "CURRENT.json").write_bytes(encoded({
        "schema": "paper-studio.literature-library-current.v1", "project_id": scope["project_id"],
        "version": next_path.name, "manifest_sha256": digest((next_path / "manifest.json").read_bytes()),
    }))
    cloud.missing_etag = reason == "etag"
    cloud.reject_patch = reason == "precondition"
    with pytest.raises(StudioError):
        run(next_path)
    assert (state / "current-published.json").read_bytes() == previous
    failed = json.loads((state / (next_path.name + ".json")).read_text())
    assert not failed["sync_complete"]
    assert first["version"].encode() in cloud.protocol.files[first["stable_entry_file_id"]][1]


def test_actual_library_store_manifest_publishes_without_translation(setup):
    from paper_studio.references.library_store import refresh_library
    cfg, scope, cloud, path, state, run = setup
    snapshot = {"schema": "zotero-native-snapshot.v1", "library": {"type": "user", "local_id": 0},
                "project_id": scope["project_id"], "project_revision": scope["project_revision"],
                "collection_parent_keys": {"COLL0001": []}, "selected_items": []}
    library_root = path.parent.parent.parent / "actual-store"
    prepared = refresh_library(library_root, scope, zotero_snapshot=snapshot)
    result = run(prepared["version_dir"])
    assert result["sync_complete"] and result["published_current"]
    assert result["manifest_sha256"] == prepared["manifest_sha256"]
    assert result["stable_manifest_sha256"] == prepared["manifest_sha256"]


def test_restart_adopts_only_the_unique_verified_navigation(setup):
    cfg, scope, cloud, path, state, run = setup
    first = run()
    second = publish.publish_library("fixture-config", scope, path, state_root=state.parent / "restarted-state",
                                     authorized=True, drive=cloud)
    assert second["sync_complete"] and second["stable_entry_file_id"] == first["stable_entry_file_id"]
    assert len(cloud.uploads) == 7 and cloud.patches == []


@pytest.mark.parametrize("visible", [False, True])
def test_stable_create_response_loss_reconciles_without_duplicate_post(setup, visible):
    cfg, scope, cloud, path, state, run = setup
    stable_name = "knowledge-current-" + digest(scope["project_id"].encode())[:24] + ".md"
    cloud.fail_upload, cloud.unknown_before_create = stable_name, not visible
    with pytest.raises(StudioError):
        run()
    assert not (state / "current-published.json").exists()
    cloud.fail_upload = None
    if visible:
        assert run()["sync_complete"]
    else:
        with pytest.raises(StudioError) as error:
            run()
        assert error.value.code == "DRIVE_RECOVERY_UNCERTAIN"
    assert cloud.uploads.count(stable_name) == 1
