"""Explicit root and scope binding for local scientific project analysis."""
from __future__ import annotations

from pathlib import Path

from paper_studio.security.policy import fail, no_links, relpath

DEFAULT_WRITABLE_ROOTS = ["research-analysis"]
DEFAULT_READONLY_ROOTS = [
    "data", "datasets", "raw", "raw_data", "frozen", "checkpoints", "weights", "results",
]
PROFILE = "research-project.v1"


def _scopes(value, field):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        fail("CONFIG_INVALID", "Research scopes must be lists of project-relative paths", field=field)
    if len(value) != len(set(value)):
        fail("CONFIG_INVALID", "Research scopes must be unique", field=field)
    for item in value:
        relpath(item)
    return value


def validate_config(cfg):
    """Return an explicit analysis binding, or None for existing paper configs."""
    value = cfg.get("research_project")
    if value is None:
        return None
    required = {"root", "writable_roots", "readonly_roots", "paper_roots"}
    if not isinstance(value, dict) or not required <= value.keys() or value.keys() - required - {"recipes"}:
        fail("CONFIG_INVALID", "Research binding requires an explicit root and path scopes")
    if not isinstance(value["root"], str):
        fail("CONFIG_INVALID", "Research root must be an absolute path")
    root = no_links(Path(value["root"]))
    if not root.is_dir():
        fail("CONFIG_INVALID", "Research project root is missing")
    writable = _scopes(value["writable_roots"], "writable_roots")
    readonly = _scopes(value["readonly_roots"], "readonly_roots")
    papers = _scopes(value["paper_roots"], "paper_roots")
    for scope in writable:
        candidate = Path(scope)
        if any(candidate == Path(paper) or candidate.is_relative_to(paper) or Path(paper).is_relative_to(candidate)
               for paper in papers):
            fail("CONFIG_INVALID", "Research writable scopes overlap a paper workspace")
        if any(candidate == Path(item) or candidate.is_relative_to(item) for item in readonly):
            fail("CONFIG_INVALID", "Research writable scope is readonly")
    paper = no_links(Path(cfg["project_root"]))
    if paper != root:
        if not paper.is_relative_to(root):
            fail("CONFIG_INVALID", "Research root must contain the selected paper workspace")
        relative = paper.relative_to(root).as_posix()
        if not any(relative == item or Path(relative).is_relative_to(item) for item in papers):
            fail("CONFIG_INVALID", "Selected paper workspace needs explicit research write protection")
    protected = [cfg.get("state_root"), cfg.get("_config_path")]
    protected.extend(cfg.get("credentials", {}).values())
    artifact = no_links(Path(cfg["artifact_root"]))
    paper_artifact = paper != root and artifact.is_relative_to(paper)
    if not paper_artifact:
        protected.append(str(artifact))
    for name in protected:
        if name is None:
            continue
        candidate = no_links(Path(name))
        if candidate.is_relative_to(root) or root.is_relative_to(candidate):
            fail("CONFIG_INVALID", "Research root overlaps private configuration, credentials or runtime storage")
    from paper_studio.research.recipes import validate_recipes
    validate_recipes(cfg)
    return value


def describe(cfg):
    value = validate_config(cfg)
    if value is None:
        return {"enabled": False}
    return {
        "enabled": True,
        "root": value["root"],
        "writable_roots": value["writable_roots"],
        "readonly_roots": value["readonly_roots"],
        "paper_roots": value["paper_roots"],
        "recipes": sorted(value.get("recipes", {})),
        "authorization": "explicit_local_configuration",
    }
