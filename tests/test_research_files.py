"""Research file boundary and bounded transport regressions."""
from pathlib import Path
import json
import os

import pytest

from paper_studio.research import files
from paper_studio.security.policy import StudioError


@pytest.fixture
def cfg(tmp_path):
    root = tmp_path / "research"
    root.mkdir()
    (root / "PaperWriting").mkdir()
    state = tmp_path / "private"
    value = {
        "project_id": "research-fixture", "project_root": str(root / "PaperWriting"),
        "artifact_root": str(root / "PaperWriting/builds"), "state_root": str(state),
        "research_project": {"root": str(root), "writable_roots": ["src", "research-analysis"],
                             "readonly_roots": ["data", "frozen"], "paper_roots": ["PaperWriting"]},
    }
    files.close_directory_cursors()
    yield value
    files.close_directory_cursors()


def test_paged_text_does_not_split_unicode_or_read_all_input(cfg):
    root = Path(cfg["research_project"]["root"])
    value = ("方法α🙂\n" * 20000).encode()
    path = root / "method.txt"
    path.write_bytes(value)
    chunks = []
    offset = 0
    revision = None
    while offset is not None:
        piece = files.read_text(cfg, "method.txt", offset, 1001, revision)
        assert piece["chunk_bytes"] <= 1001
        revision = piece["revision"]
        chunks.append(piece["text"])
        offset = piece["next_offset"]
    assert "".join(chunks).encode() == value
    assert all(len(json.dumps(files.read_text(cfg, "method.txt", 0, 65536)).encode()) < 1048576 for _ in range(1))


def test_large_sparse_file_range_reads_only_requested_bytes(cfg, monkeypatch):
    root = Path(cfg["research_project"]["root"])
    path = root / "large.txt"
    with path.open("wb") as handle:
        handle.write(b"header\n")
        handle.seek(80 * 1024 * 1024)
        handle.write(b"tail")
    calls = []
    pread = os.pread
    def bounded(descriptor, count, offset):
        calls.append(count)
        return pread(descriptor, count, offset)
    monkeypatch.setattr(files.os, "pread", bounded)
    result = files.read_text(cfg, "large.txt", 0, 7)
    assert result["text"] == "header\n"
    assert result["bytes"] > 80 * 1024 * 1024 and calls == [7]


def test_read_revision_rejects_changed_input(cfg):
    root = Path(cfg["research_project"]["root"])
    path = root / "method.py"
    path.write_text("a = 1\n")
    revision = files.read_text(cfg, "method.py")["revision"]
    path.write_text("a = 2\n")
    with pytest.raises(StudioError) as error:
        files.read_text(cfg, "method.py", expected_revision=revision)
    assert error.value.code == "REVISION_CONFLICT"


def test_file_changed_while_open_is_rejected(cfg):
    root = Path(cfg["research_project"]["root"])
    path = root / "input.csv"
    path.write_text("x\n1\n")
    with pytest.raises(StudioError) as error:
        with files.open_file(cfg, "input.csv"):
            path.write_text("x\n2\n")
    assert error.value.code == "REVISION_CONFLICT"


def test_directory_stream_pages_do_not_repeat_or_rescan(cfg, monkeypatch):
    root = Path(cfg["research_project"]["root"])
    for n in range(257):
        (root / f"data-{n:04}.csv").write_text("x\\n1\\n")
    monkeypatch.setattr(files, "STREAM_SCAN_ENTRIES", 31)
    results = []
    cursor = None
    calls = 0
    while True:
        page = files.list_directory(cfg, cursor=cursor, limit=17)
        results.extend(e["path"] for e in page["entries"])
        assert len(page["entries"]) <= 17
        assert page["page_scanned_entries"] <= 31
        assert len(json.dumps(page).encode()) < files.MAX_PAGE_BYTES
        calls += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(results) == len(set(results)) == 258
    assert page["scanned_entries"] == 258 and calls > 1


def test_directory_change_fences_previous_cursor(cfg):
    root = Path(cfg["research_project"]["root"])
    for name in ("a.txt", "b.txt"):
        (root / name).write_text(name)
    first = files.list_directory(cfg, limit=1)
    (root / "c.txt").write_text("new")
    with pytest.raises(StudioError) as error:
        files.list_directory(cfg, cursor=first["next_cursor"], limit=1)
    assert error.value.code == "REVISION_CONFLICT"


def test_cached_file_edit_invalidates_cursor_retry(cfg):
    root = Path(cfg["research_project"]["root"])
    for name in ("a.txt", "b.txt", "c.txt"):
        (root / name).write_text("old")
    first = files.list_directory(cfg, limit=1, pattern="*.txt")
    response = files.list_directory(cfg, cursor=first["next_cursor"], limit=1, pattern="*.txt")
    selected = root / response["entries"][0]["path"]
    selected.write_text("new data")
    with pytest.raises(StudioError) as error:
        files.list_directory(cfg, cursor=first["next_cursor"], limit=1, pattern="*.txt")
    assert error.value.code == "REVISION_CONFLICT"
    assert selected.read_text() == "new data"


def test_stream_scan_budget_permits_empty_filtered_pages(cfg, monkeypatch):
    root = Path(cfg["research_project"]["root"])
    for number in range(13):
        (root / f"item-{number}.txt").write_text("sample")
    monkeypatch.setattr(files, "STREAM_SCAN_ENTRIES", 3)
    cursor = None
    pages = []
    while True:
        page = files.list_directory(cfg, pattern="*.csv", cursor=cursor)
        pages.append(page)
        assert page["entries"] == [] and page["page_scanned_entries"] <= 3
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(pages) > 1 and pages[-1]["scanned_entries"] == 14


def test_safe_small_create_patch_and_compare_revision(cfg):
    created = files.write_text(cfg, "src/method.py", "print('方法')\n", "absent")
    assert created["operation"] == "create"
    before = files.read_text(cfg, "src/method.py")
    changed = files.patch_text(cfg, "src/method.py", 7, 13, "研究", before["revision"])
    assert changed["previous_revision"] == before["revision"]
    assert files.read_text(cfg, "src/method.py")["text"] == "print('研究')\n"
    with pytest.raises(StudioError) as error:
        files.write_text(cfg, "src/method.py", "bad", created["revision"])
    assert error.value.code == "REVISION_CONFLICT"


@pytest.mark.parametrize("name", [
    "../outside.txt", "/outside.txt", "src/.env", "src/api-token.json",
    "src/key.pem", ".git/config", "src/secrets/private.txt", ".GIT/config", "src/.ENV.EXAMPLE",
])
def test_sensitive_or_escaping_paths_are_rejected(cfg, name):
    with pytest.raises(StudioError) as error:
        files.read_text(cfg, name)
    assert error.value.code == "PATH_DENIED"


@pytest.mark.parametrize("name", [
    "data/results.csv", "frozen/run.json", "src/raw/run.csv",
    "src/PaperWriting/manuscript.tex", "PaperWriting/reviews/new.tex",
    "other/new.py",
])
def test_write_scopes_keep_raw_frozen_paper_and_unadmitted_files_safe(cfg, name):
    with pytest.raises(StudioError) as error:
        files.write_text(cfg, name, "overwritten", "absent")
    assert error.value.code == "WRITE_DENIED"


def test_single_link_policy_rejects_symlinks_and_hardlinks(cfg, tmp_path):
    root = Path(cfg["research_project"]["root"])
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    (root / "symlink.txt").symlink_to(outside)
    os.link(outside, root / "hardlink.txt")
    for name in ("symlink.txt", "hardlink.txt"):
        with pytest.raises(StudioError) as error:
            files.read_text(cfg, name)
        assert error.value.code == "PATH_DENIED"
    entries = files.list_directory(cfg)["entries"]
    assert all(e["path"] not in {"symlink.txt", "hardlink.txt"} for e in entries)


def test_private_state_cannot_be_read_from_broad_root(cfg):
    root = Path(cfg["research_project"]["root"])
    cfg["state_root"] = str(root / "private-state")
    Path(cfg["state_root"]).mkdir()
    (Path(cfg["state_root"]) / "record.json").write_text("private")
    with pytest.raises(StudioError) as error:
        files.read_text(cfg, "private-state/record.json")
    assert error.value.code == "CONFIG_INVALID"


def test_create_never_replaces_a_file_that_appears_concurrently(cfg, monkeypatch):
    real_link = os.link
    root = Path(cfg["research_project"]["root"])
    def race(source, destination, **kwargs):
        (root / "src/new.py").write_text("other writer")
        return real_link(source, destination, **kwargs)
    monkeypatch.setattr(files.os, "link", race)
    with pytest.raises(StudioError) as error:
        files.write_text(cfg, "src/new.py", "ours", "absent")
    assert error.value.code == "REVISION_CONFLICT"
    assert (root / "src/new.py").read_text() == "other writer"


def test_patch_byte_ranges_must_align_with_utf8(cfg):
    created = files.write_text(cfg, "src/method.py", "方法\n", "absent")
    with pytest.raises(StudioError) as error:
        files.patch_text(cfg, "src/method.py", 1, 3, "bad", created["revision"])
    assert error.value.code == "TEXT_ENCODING"


def test_name_pattern_pages_bind_cursor_and_retry_is_idempotent(cfg):
    root = Path(cfg["research_project"]["root"])
    for name in ("a.py", "b.py", "c.py", "data.csv"):
        (root / name).write_text("sample")
    page = files.list_directory(cfg, pattern="*.py", limit=1)
    final = files.list_directory(cfg, pattern="*.py", limit=1, cursor=page["next_cursor"])
    repeat = files.list_directory(cfg, pattern="*.py", limit=1, cursor=page["next_cursor"])
    assert repeat == final
    assert final["entries"][0]["path"] != page["entries"][0]["path"]
    with pytest.raises(StudioError) as error:
        files.list_directory(cfg, pattern="*.csv", limit=1, cursor=page["next_cursor"])
    assert error.value.code == "INVALID_ARGUMENT"


def test_exact_name_and_known_file_stat_need_no_directory_scan(cfg, monkeypatch):
    root = Path(cfg["research_project"]["root"])
    (root / "sample.csv").write_text("x\\n1\\n")
    monkeypatch.setattr(files.os, "scandir", lambda *args: pytest.fail("unexpected directory scan"))
    page = files.list_directory(cfg, pattern="sample.csv")
    assert page["order"] == "exact_filename" and page["entries"][0]["path"] == "sample.csv"
    assert files.stat_path(cfg, "sample.csv")["kind"] == "file"
    assert files.stat_path(cfg, ".")["kind"] == "directory"
    assert files.list_directory(cfg, pattern="missing.csv")["entries"] == []


def test_directory_streams_expire_and_release_resources(cfg, monkeypatch):
    root = Path(cfg["research_project"]["root"])
    for name in ("a.txt", "b.txt", "c.txt"):
        (root / name).write_text("x")
    first = files.list_directory(cfg, limit=1)
    baseline = len(list(Path("/proc/self/fd").iterdir()))
    monkeypatch.setattr(files, "STREAM_TTL_SECONDS", 0)
    with pytest.raises(StudioError) as error:
        files.list_directory(cfg, cursor=first["next_cursor"], limit=1)
    assert error.value.code == "DIRECTORY_CURSOR_EXPIRED"
    assert len(list(Path("/proc/self/fd").iterdir())) < baseline


def test_directory_streams_limit_active_sessions_and_reject_old_retry(cfg, monkeypatch):
    root = Path(cfg["research_project"]["root"])
    for number in range(10):
        (root / f"item-{number}.txt").write_text("x")
    monkeypatch.setattr(files, "MAX_DIRECTORY_STREAMS", 2)
    first = files.list_directory(cfg, limit=1)
    files.list_directory(cfg, limit=1)
    files.list_directory(cfg, limit=1)
    assert len(files._STREAMS) == 2
    with pytest.raises(StudioError) as error:
        files.list_directory(cfg, cursor=first["next_cursor"], limit=1)
    assert error.value.code == "DIRECTORY_CURSOR_EXPIRED"


def test_directory_stream_simulated_service_restart(cfg):
    root = Path(cfg["research_project"]["root"])
    for name in ("a.txt", "b.txt"):
        (root / name).write_text("x")
    first = files.list_directory(cfg, limit=1)
    files.close_directory_cursors()
    with pytest.raises(StudioError) as error:
        files.list_directory(cfg, cursor=first["next_cursor"], limit=1)
    assert error.value.code == "DIRECTORY_CURSOR_EXPIRED"


def test_nested_paper_only_returns_dedicated_tool_navigation(cfg):
    root = Path(cfg["research_project"]["root"])
    (root / "PaperWriting/private.tex").write_text("paper content")
    entry = next(e for e in files.list_directory(cfg)["entries"] if e["path"] == "PaperWriting")
    assert entry["kind"] == "paper_workspace" and "paper_read_files" in entry["use_tools"]
    assert files.stat_path(cfg, "PaperWriting")["kind"] == "paper_workspace"
    for operation in (
        lambda: files.read_text(cfg, "PaperWriting/private.tex"),
        lambda: files.list_directory(cfg, "PaperWriting"),
    ):
        with pytest.raises(StudioError) as error:
            operation()
        assert error.value.code == "PAPER_WORKSPACE_ACCESS"


def test_modification_during_replacement_is_fenced_and_descriptors_close(cfg, monkeypatch):
    root = Path(cfg["research_project"]["root"])
    original = files.write_text(cfg, "src/method.py", "before", "absent")
    write = files.os.write
    called = False
    def race(descriptor, data):
        nonlocal called
        if not called:
            called = True
            (root / "src/method.py").write_text("concurrent writer")
        return write(descriptor, data)
    monkeypatch.setattr(files.os, "write", race)
    before = len(list(Path("/proc/self/fd").iterdir()))
    with pytest.raises(StudioError) as error:
        files.write_text(cfg, "src/method.py", "ours", original["revision"])
    assert error.value.code == "REVISION_CONFLICT"
    assert (root / "src/method.py").read_text() == "concurrent writer"
    assert len(list(Path("/proc/self/fd").iterdir())) == before


def test_replace_rejects_existing_binary_file(cfg):
    root = Path(cfg["research_project"]["root"])
    (root / "src").mkdir()
    path = root / "src/binary.bin"
    original = bytes([0, 128]) + b"payload"
    path.write_bytes(original)
    revision = files.stat_path(cfg, "src/binary.bin")["revision"]
    with pytest.raises(StudioError) as error:
        files.write_text(cfg, "src/binary.bin", "replacement", revision)
    assert error.value.code in {"TEXT_ENCODING", "BINARY_INPUT"}
    assert path.read_bytes() == original


def test_replace_retains_the_original_permission_bits(cfg):
    root = Path(cfg["research_project"]["root"])
    (root / "src").mkdir()
    path = root / "src/method.py"
    path.write_text("before")
    path.chmod(0o764)
    actual_mode = path.stat().st_mode & 0o777
    previous = files.read_text(cfg, "src/method.py")["revision"]
    files.write_text(cfg, "src/method.py", "after", previous)
    assert path.stat().st_mode & 0o777 == actual_mode


def test_replaced_drvfs_target_is_checked_after_new_handle_closes(cfg, monkeypatch):
    original = files.write_text(cfg, "src/method.py", "before", "absent")
    real_open, real_close, real_stat, real_replace = os.open, os.close, os.stat, os.replace
    retained = set()
    published = False
    def opened(name, flags, *args, **kwargs):
        descriptor = real_open(name, flags, *args, **kwargs)
        if isinstance(name, str) and name.startswith(".research-write-"):
            retained.add(descriptor)
        return descriptor
    def closed(descriptor):
        retained.discard(descriptor)
        return real_close(descriptor)
    def replace(*args, **kwargs):
        nonlocal published
        result = real_replace(*args, **kwargs)
        published = True
        return result
    def stat_current(name, *args, **kwargs):
        if published and name == "method.py" and retained:
            raise FileNotFoundError("DrvFS target is pending until replacement handle closes")
        return real_stat(name, *args, **kwargs)
    monkeypatch.setattr(files.os, "open", opened)
    monkeypatch.setattr(files.os, "close", closed)
    monkeypatch.setattr(files.os, "replace", replace)
    monkeypatch.setattr(files.os, "stat", stat_current)
    result = files.write_text(cfg, "src/method.py", "after", original["revision"])
    assert result["bytes"] == 5 and not retained


def test_named_pipe_cannot_be_read_as_a_research_file(cfg):
    root = Path(cfg["research_project"]["root"])
    try:
        os.mkfifo(root / "pipe")
    except OSError as error:
        if error.errno in (1, 13, 95):
            pytest.skip("This filesystem does not provide POSIX named pipes")
        raise
    with pytest.raises(StudioError) as error:
        files.read_text(cfg, "pipe")
    assert error.value.code == "PATH_DENIED"


@pytest.mark.parametrize("name", [
    ".npmrc", ".pypirc", ".netrc", "_netrc", ".git-credentials",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "ID_ED25519_SK",
    ".AWS", ".SSH", ".AZURE", ".KUBE", ".GNUPG", ".DOCKER",
])
def test_project_private_files_are_hidden_from_all_file_entry_points(cfg, name):
    root = Path(cfg["research_project"]["root"])
    path = root / "src" / name
    path.parent.mkdir(exist_ok=True)
    if name.casefold() in {".aws", ".ssh", ".azure", ".kube", ".gnupg", ".docker"}:
        path.mkdir()
        (path / "example.txt").write_text("synthetic private configuration")
        requested = "src/" + name + "/example.txt"
    else:
        path.write_text("synthetic private configuration")
        requested = "src/" + name
    assert not files.list_directory(cfg, "src")["entries"]
    for operation in (
        lambda: files.stat_path(cfg, requested),
        lambda: files.read_text(cfg, requested),
        lambda: files.write_text(cfg, requested, "new", "absent"),
        lambda: files.list_directory(cfg, "src", pattern=name),
    ):
        with pytest.raises(StudioError) as error:
            operation()
        assert error.value.code == "PATH_DENIED"
    with pytest.raises(StudioError) as error:
        with files.open_file(cfg, requested):
            pytest.fail("Local analysis must not receive private credentials")
    assert error.value.code == "PATH_DENIED"


def test_public_keys_and_method_names_remain_readable(cfg):
    root = Path(cfg["research_project"]["root"])
    (root / "src").mkdir()
    for name in ("id_rsa.pub", "id_ed25519.pub", "tokenizer.py", "tokenization.csv"):
        (root / "src" / name).write_text("synthetic public method or key")
        assert files.read_text(cfg, "src/" + name)["text"] == "synthetic public method or key"
    assert {e["path"] for e in files.list_directory(cfg, "src")["entries"]} == {
        "src/id_rsa.pub", "src/id_ed25519.pub", "src/tokenizer.py", "src/tokenization.csv",
    }


def test_readonly_scope_case_alias_does_not_enable_writes(cfg):
    root = Path(cfg["research_project"]["root"])
    (root / "src/PROTECTED").mkdir(parents=True)
    (root / "src/PROTECTED/data.csv").write_text("original")
    cfg["research_project"]["readonly_roots"].append("src/protected")
    with pytest.raises(StudioError) as error:
        files.write_text(cfg, "src/PROTECTED/data.csv", "changed",
                         files.stat_path(cfg, "src/PROTECTED/data.csv")["revision"])
    assert error.value.code == "WRITE_DENIED"
    assert (root / "src/PROTECTED/data.csv").read_text() == "original"
