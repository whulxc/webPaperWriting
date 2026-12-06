"""Build and inspect a portable public source candidate from explicit inputs."""
from __future__ import annotations

import argparse
from gzip import GzipFile
import io
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import tomllib
import zipfile

from management import paper_editor_package

PUBLIC_FILES = (
    'management/__init__.py', 'management/paper_editor_package.py',
    'management/paper_review_comments.py', 'management/public_source.py',
    'management/paper_handoff_import.py', 'management/paper_project.py',
    'management/paper_chat_target.py', 'tests/test_paper_chat_target.py',
    'management/paper_server_read.py', 'tests/test_paper_server_management.py',
    'tests/test_paper_server_surface.py', 'tests/test_research_server_binding.py',
    'tests/test_research_server_worker.py',
    'tests/test_research_review_asset.py', 'tests/test_project_codex_gateway.py',
    'tests/test_codex_session_service.py', 'tests/test_codex_session_recovery.py',
    'tests/test_codex_recovery_task.py', 'tests/test_codex_desktop_grant.py', 'tests/test_codex_desktop_queue.py',
    'management/paper_codex_defaults.py', 'tests/test_codex_desktop_defaults.py', 'tests/test_codex_wsl_host.py',
    'tests/test_paper_deploy.py',
    'management/paper_review_display_cli.py', 'tests/test_review_display_cli.py',
    'management/paper_codex_sessions.py', 'tests/test_paper_codex_management.py',
    'tests/test_codex_tool_catalog.py', 'tests/test_codex_delegation_bootstrap.py',
    'tests/test_chat_writing_route.py', 'tests/test_skill_license_packaging.py', 'tests/test_codex_ticket_state_gap.py', 'tests/test_drive_verify_trashed.py', 'tests/test_gateway_routing_revision.py',
    'tests/test_detailed_plan_bootstrap.py', 'tests/test_paper_bootstrap.py',
    'tests/test_paper_editor_package_utf8.py', 'tests/test_paper_editor_snapshot.py',
    'management/paper_submission_check.py', 'management/paper_research_project.py',
    'tests/test_research_analysis.py', 'tests/test_research_files.py',
    'tests/test_research_recipes.py', 'tests/test_research_project_setup.py',
    'tests/test_research_gateway.py', 'tests/test_gateway_research_read_compat.py',
    'tests/test_literature_corpus.py', 'tests/test_corpus_observe.py',
    'tests/test_corpus_retrieve.py', 'tests/test_corpus_handoff.py',
    'tests/test_corpus_runtime.py', 'tests/test_library_store.py',
    'tests/test_library_sources.py', 'tests/test_library_publish.py', 'tests/test_library_project.py',
    'tests/test_bundled_literature_engine.py',
    'tests/test_corpus_setup.py', 'tests/test_library_host.py',
    'tests/test_library_workflow.py',
    'tests/test_library_bibliography.py', 'tests/test_library_drive_cache.py', 'tests/test_library_connector.py',
    'tests/test_library_recall.py', 'tests/test_project_literature_context.py',
    'examples/literature_corpus/run.py',
    'examples/bilingual_sections/run.py', 'examples/bilingual_sections/README.md',
    'examples/submission_selection/README.md',
    'instances/rebind-instance.template.json', 'instances/instance.template.json',
    'docs/DRIVE_REVIEW_COMMENTS.md', 'docs/SCIENTIFIC_FIGURE_ARTIFACTS.md',
    'tests/test_scientific_figure_gateway.py', 'tests/test_desktop_artifact_transfer.py',
    'tests/test_pptx_math_text.py', 'tests/test_pptx_process_identity.py',
    'tests/test_pdf_preview.py', 'tests/test_archive_delivery.py',
    'tests/test_extension_bridge.py', 'tests/test_rebind_transaction.py',
    'tests/run_pdf_preview_browser.cjs', 'tests/run_pdf_preview_browser.md',
    'tests/test_paper_bootstrap_handoff.py', 'tests/test_chapter_workflow.py',
    'tests/test_drive_review_comments.py', 'tests/test_version_history_bilingual.py',
    'tests/publication_fixture.py', 'tests/test_history_objects.py',
    'tests/test_public_source.py', 'tests/test_paper_editor_style_component.py',
    'tests/test_paper_editor_full_workflow.py', 'tests/test_longchain_contract.py',
    'tests/test_paper_handoff_import.py', 'tests/test_demo.py',
    'tests/test_public_portability.py', 'tests/test_paper_submission_check.py',
)
PUBLIC_EXTRAS = (
    '.gitattributes', 'AGENTS.md', 'CHANGELOG.md', 'CONTRIBUTING.md',
    'README.zh-CN.md', 'README.en.md', 'docs/media/writing-loop.svg', 'SECURITY.md',
    '.github/ISSUE_TEMPLATE/bug.yml', '.github/ISSUE_TEMPLATE/config.yml',
    '.github/ISSUE_TEMPLATE/feature.yml', '.github/workflows/fixture-checks.yml',
    'docs/AI_ONBOARDING.md', 'docs/COMPATIBILITY.md', 'docs/INSTALL.md',
    'docs/APP_CHAT_ROUTING.md', 'docs/SERVER_READ.md', 'docs/PROJECT_CODEX.md',
    'docs/WORKFLOW.md', 'docs/RESEARCH_PROJECT.md', 'docs/PROJECT_LITERATURE.md',
    'docs/PAPERQA_SETUP.md', 'docs/LITERATURE_QUICKSTART.md',
    'examples/quickstart/README.md', 'scripts/install-codex-recovery.ps1',
    'examples/quickstart/workflow.svg', 'integrations/mcp/export_contracts.py',
    'integrations/mcp/stdio-demo.json', 'integrations/mcp/stdio-project.json',
)
BLOCKED_PARTS = frozenset({
    '.git', '.ssh', '.codex', 'credentials', 'secrets', '__pycache__',
    'audit', 'checkpoints', 'private', 'local',
})
PATTERNS = {
    'credential': re.compile(
        r'-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----|'
        r'\b(?:sk-(?:proj-)?[a-zA-Z0-9_-]{20,}|gh[pours]_[a-zA-Z0-9]{30,}|'
        r'github_pat_[a-zA-Z0-9_]{35,}|AIza[\w-]{32,}|ya29\.[\w-]{25,}|'
        r'eyJ[\w-]{5,}\.[\w-]{10,}\.[\w-]{10,})\b'
    ),
    'private-drive': re.compile(
        r'drive\.google\.com/(?:file/d/|drive/(?:u/\d+/)?folders/|open\?id=)'
        r'[A-Za-z0-9_-]{18,}'
    ),
    'private-chat': re.compile(r'chatgpt\.com/(?:c/|g/g-p-)[A-Za-z0-9_-]{10,}'),
    'personal-path': re.compile(
        r'/ho' r'me/(?!user(?:/|\b)|example(?:/|\b))[^/\s"\x27]+/|'
        r'/mnt/[a-z]/(?:DATA|codex-workspace|codex-runtime)/|'
        r'[A-Z]:[/\\]+(?:DATA|codex-workspace|codex-runtime)(?:[/\\]|\b)|'
        r'[A-Z]:[/\\]+Users[/\\]+(?!(?:Public|user|example|YOU)[/\\])[^/\\\s\x22\x27]+[/\\]',
        re.IGNORECASE
    ),
    'private-project': re.compile(r'\bsense2space\b|\bvlm[24]gnss\b|references/(?:if|v6)/', re.IGNORECASE),
    'private-instance': re.compile(
        r'\b(?:plugin_asdk_app_|asdk_app_|pluginrel_|tunnel_)'
        r'(?!0{32}\b|a{32}\b|b{32}\b)[a-f0-9]{24,}\b'
    ),
}


def assets(root):
    """Map public relative names to the single maintenance source of each file."""
    from management import paper_release
    root = Path(root)
    _, runtime = paper_release.source_files(root)
    members = {path.relative_to(root).as_posix(): path for path in runtime}
    documentation = root / 'distribution' if (root / 'distribution/pyproject.toml').is_file() else root
    for name in ('README.md', 'USER_GUIDE.md', 'LICENSE', 'NOTICE', 'pyproject.toml', '.gitignore'):
        members[name] = documentation / name
    for name in PUBLIC_FILES:
        members[name] = root / name
    public_root = documentation / 'public' if documentation != root else root
    for name in PUBLIC_EXTRAS:
        members[name] = public_root / name
    # Additional regression modules are maintained by their implementation owners.
    for pattern in ('tests/test_project_lifecycle*.py', 'tests/test_paper_project*.py',
                    'tests/test_pdf_preview_current*.py', 'tests/test_current_pdf*.py',
                    'tests/test_binding_lifecycle*.py'):
        for path in root.glob(pattern):
            members[path.relative_to(root).as_posix()] = path
    for name in paper_editor_package.source_manifest()['files']:
        relative = 'skills/paper-editor/' + name
        members[relative] = root / relative
    return members


def public_bytes(name, raw):
    """Remove a legacy private reference from public documentation only.

    The maintenance original is preserved. Public skill packages are built from
    the exported tree, so their hashes describe the actual public bytes.
    """
    preserve_bytes = (
        '/preview_vendor/' in name
        or name in {
            'skills/paper-editor/references/anti-defensive-writing.md',
            'skills/paper-editor/references/anti-defensive-writing-LICENSE.md',
        }
    )
    # Match the public Git text attributes. Vendor hashes and licensed rulebook
    # bytes remain exact according to their explicit -text entries.
    if not preserve_bytes and b'\0' not in raw:
        raw = raw.replace(b'\r\n', b'\n')
    if name.endswith('.py'):
        text = raw.decode('utf-8')
        text = re.sub(r'(?m)^Audited sources: references/[^\n]+',
                      'Audited sources are retained in maintainer provenance records.', text)
        text = re.sub(r'(?m)^Provenance: references/[^\n]+\n[^\n]*revision\)\.',
                      'Maintainer provenance records retain the original audited revisions.', text)
        return text.encode('utf-8')
    if not name.endswith('.md'):
        return raw
    value = raw.decode('utf-8')
    if name.startswith('skills/paper-editor/'):
        lines = []
        for line in value.splitlines(keepends=True):
            if PATTERNS['private-drive'].search(line):
                lines.append(
                    '视觉参考由当前项目提供并登记来源、图号和阅读范围。'
                    '从目标期刊官网获取模板，按原文许可访问参考材料。\n'
                )
            else:
                lines.append(line)
        value = ''.join(lines)
        value = re.sub(r'小江\s*[1-4１-４](?:\s*[/、至–-]\s*[1-4１-４])*\s*号?', '项目连接', value)
        value = value.replace('小江', '项目连接')
    return value.encode('utf-8')


def scan_members(members):
    """Return locations and categories only, never credential-like matches."""
    findings = []
    for name, raw in sorted(members.items()):
        path = PurePosixPath(name)
        if (path.is_absolute() or '..' in path.parts or '\\' in name
                or BLOCKED_PARTS.intersection(part.lower() for part in path.parts)
                or path.name in {'PROJECT_MEMORY.md', 'HANDOFF.md', '.app.json'}
                or path.suffix.lower() in {'.pyc', '.pdf', '.pptx', '.docx', '.sqlite', '.db', '.pem', '.key'}):
            findings.append({'path': name, 'category': 'private-or-unsafe-member', 'line': None})
            continue
        try:
            value = raw.decode('utf-8')
        except UnicodeDecodeError:
            # Vendor CMaps and generated assets may be binary, but credentials
            # are UTF-8/ASCII and still inspected through a bounded decode.
            value = raw.decode('utf-8', errors='replace')
        for category, pattern in PATTERNS.items():
            for line, text in enumerate(value.splitlines(), 1):
                if pattern.search(text):
                    findings.append({'path': name, 'category': category, 'line': line})
    return findings


def source_contents(root):
    """Prepare public bytes and a runtime-derived MCP catalog before writing."""
    from management import paper_release
    members = {name: public_bytes(name, paper_release.ordinary(path).read_bytes())
               for name, path in assets(root).items()}
    from paper_studio import __version__
    from paper_studio.contracts import TOOLS
    from paper_studio.gateway.protocol import SUPPORTED_VERSIONS
    catalog = {
        'software_version': __version__,
        'transport': 'stdio',
        'protocol_versions': list(SUPPORTED_VERSIONS),
        'tool_admission': 'Discover with tools/list and check project authorization with paper_capabilities.',
        'tools': sorted(TOOLS, key=lambda tool: tool['name']),
    }
    members['integrations/mcp/tools.schema.json'] = (
        json.dumps(catalog, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    ).encode('utf-8')
    findings = scan_members(members)
    if findings:
        raise ValueError('Public source scan failed: ' + json.dumps(findings, ensure_ascii=False))
    return members


def scan_archive(path):
    """Inspect final source, wheel or skill files without extracting them."""
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError('Canonical absolute archive path required')
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('Ordinary archive file required')
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            names = [item.filename for item in archive.infolist() if not item.is_dir()]
            if len(names) != len(set(names)):
                raise ValueError('Duplicate public archive member')
            members = {name: archive.read(name) for name in names}
    else:
        with tarfile.open(path) as archive:
            items = archive.getmembers()
            if any(not item.isfile() for item in items):
                raise ValueError('Public source archive must contain regular files only')
            if len(items) != len({item.name for item in items}):
                raise ValueError('Duplicate public archive member')
            members = {item.name: archive.extractfile(item).read() for item in items}
    return {'artifact': path.name, 'members': len(members), 'findings': scan_members(members)}


def write_candidate(output):
    from management import paper_release
    output = paper_release.ordinary(Path(output))
    root = Path(__file__).resolve().parents[1]
    contents = source_contents(root)
    project_name = tomllib.loads(contents['pyproject.toml'].decode())['project']['name']
    archive = io.BytesIO()
    with GzipFile(fileobj=archive, mode='wb', mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode='w|') as tar:
            for name, data in sorted(contents.items()):
                header = tarfile.TarInfo(f'{project_name}/{name}')
                header.mode = 0o644
                header.size = len(data)
                tar.addfile(header, io.BytesIO(data))
    with output.open('xb') as stream:
        stream.write(archive.getbuffer())
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument('--output', help='Create a new absolute source archive')
    options.add_argument('--scan', help='Inspect a final source archive, wheel or skill ZIP')
    args = parser.parse_args(argv)
    if args.scan:
        report = scan_archive(args.scan)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(bool(report['findings']))
    print(write_candidate(args.output))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
