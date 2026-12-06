"""The research facade keeps project scope and transport budgets at real entry points."""
from pathlib import Path
import json

import pytest

from management.paper_research_project import research_setup
from management.paper_project import change_binding
from paper_studio.gateway.main import Gateway
from paper_studio.research.interface import TOOL_NAMES
from paper_studio.security.policy import StudioError, load_config


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "study"
    root.mkdir()
    (root / "data").mkdir()
    (root / "methods").mkdir()
    (root / "data/values.csv").write_text("value\n1\n2\n", encoding="utf-8")
    setup = research_setup(project_root=str(root), project_id="gateway-study",
                           state_root=str(tmp_path / "private"))
    config = Path(setup["config_path"])
    change_binding(config, "bound", operation_id="gateway-bind", authorized=True)
    return root, config, Gateway(config)


def call(project, name, **args):
    _, cfgpath, gateway = project
    cfg = load_config(cfgpath)
    return gateway.call(name, {"project_id": cfg["project_id"],
                              "expected_config_revision": cfg["_config_revision"], **args})


def test_research_only_gateway_discovers_local_tools_without_native(project):
    names = {t["name"] for t in project[2].handle({"method":"tools/list","params":{}})["tools"]}
    assert names == TOOL_NAMES | {"paper_capabilities", "paper_runtime_status"}
    status = project[2].call("paper_runtime_status", {})
    assert status["runtime"] == "local_research_gateway"
    capabilities = call(project, "paper_capabilities")
    assert capabilities["research_project"]["enabled"]
    assert capabilities["research_project"]["root"] == str(project[0])


def test_existing_paper_profile_hides_research_tools(tmp_path):
    from management.paper_project import setup
    root = tmp_path / "paper"
    root.mkdir()
    result = setup(project_root=str(root), project_id="paper-only", state_root=str(tmp_path/"private"))
    gateway = Gateway(result["connection"]["config_path"])
    names = {t["name"] for t in gateway.handle({"method":"tools/list","params":{}})["tools"]}
    assert not TOOL_NAMES.intersection(names)


def test_research_scope_blocks_nested_papers_credentials_and_other_projects(project):
    root = project[0]
    (root/"PaperWriting").mkdir()
    (root/"PaperWriting/draft.tex").write_text("private locked paper")
    (root/".env").write_text("fixture")
    for path in ["PaperWriting/draft.tex", ".env", "../external"]:
        with pytest.raises(StudioError):
            call(project, "research_read", path=path, action="stat")
    with pytest.raises(StudioError) as error:
        project[2].call("research_read", {"project_id":"elsewhere", "expected_config_revision":load_config(project[1])["_config_revision"], "path":"data/values.csv", "action":"stat"})
    assert error.value.code == "PROJECT_DENIED"


def test_utf8_pages_keep_bom_and_every_character(project):
    root = project[0]
    raw = "\ufeffα汉字🙂\nmethod = 测试\n".encode("utf-8")
    (root/"methods/model.py").write_bytes(raw)
    text = []
    offset = 0
    revision = None
    while True:
        args = {"path":"methods/model.py","offset":offset,"length":7}
        if revision is not None:
            args["expected_revision"] = revision
        page = call(project,"research_read",**args)
        revision = page["revision"]
        text.append(page["text"])
        if page["next_offset"] is None:
            break
        assert page["next_offset"] > offset
        offset = page["next_offset"]
    assert "".join(text).encode("utf-8") == raw


def test_find_across_scan_boundaries_and_stale_revision(project):
    root = project[0]
    data = b"a" * (256*1024-2) + "中文方法".encode() + b"tail"
    (root/"methods/model.py").write_bytes(data)
    stat = call(project,"research_read",path="methods/model.py",action="stat")
    found = call(project,"research_read",path="methods/model.py",action="find",query="中文方法",
                 expected_revision=stat["revision"])
    assert found["matches"] == [{"offset":256*1024-2,"end":256*1024-2+12}]
    (root/"methods/model.py").write_bytes(data + b"x")
    with pytest.raises(StudioError) as error:
        call(project,"research_read",path="methods/model.py",action="find",query="中文方法",
             expected_revision=stat["revision"])
    assert error.value.code == "REVISION_CONFLICT"


def test_write_and_patch_require_revision_and_current_binding(project):
    call(project,"research_write",path="research-analysis/note.txt",action="write",
                expected_revision="absent",text="alpha βeta\n")
    page = call(project,"research_read",path="research-analysis/note.txt")
    call(project,"research_write",path="research-analysis/note.txt",action="patch",
         expected_revision=page["revision"],start=0,end=5,text="done")
    assert (project[0]/"research-analysis/note.txt").read_text() == "done βeta\n"
    with pytest.raises(StudioError) as error:
        call(project,"research_write",path="research-analysis/note.txt",action="write",
             expected_revision=page["revision"],text="stale")
    assert error.value.code == "REVISION_CONFLICT"
    with pytest.raises(StudioError) as error:
        project[2].call("research_write",{"project_id":"gateway-study","path":"research-analysis/new.txt",
             "action":"write","expected_revision":"absent","text":"need revision"})
    assert error.value.code == "BINDING_REVISION_REQUIRED"


def test_argument_budget_counts_encoded_json_bytes(project):
    with pytest.raises(StudioError) as error:
        call(project,"research_write",path="research-analysis/note.txt",action="write",
             expected_revision="absent",text="汉"*22000)
    assert error.value.code == "REQUEST_TOO_LARGE"
    assert not (project[0]/"research-analysis/note.txt").exists()


def test_drive_only_blocks_new_binary_transfer_routes(project):
    cfg = json.loads(project[1].read_bytes())
    cfg["chat_file_delivery"]="drive_links_only"
    project[1].write_text(json.dumps(cfg),encoding="utf-8")
    with pytest.raises(StudioError) as error:
        call(project,"research_job_artifact",job_id="ra_"+"a"*40)
    assert error.value.code == "CHAT_FILE_DELIVERY_DISABLED"
    capability = call(project,"paper_capabilities")
    value = next(t for t in capability["tools"] if t["name"]=="research_job_artifact")
    assert value["status"] == "permission_denied"
