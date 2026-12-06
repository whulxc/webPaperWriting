"""The public export contains its portable sources and excludes local records."""
from pathlib import Path, PurePosixPath
import tarfile
import tomllib

import pytest

from management import public_source


def test_public_source_is_reproducible_and_uses_only_public_inputs(tmp_path):
    first = public_source.write_candidate(tmp_path / 'first.tar.gz')
    second = public_source.write_candidate(tmp_path / 'second.tar.gz')
    assert first.read_bytes() == second.read_bytes()
    with tarfile.open(first) as archive:
        names = set(archive.getnames())
        for member in archive.getmembers():
            path = PurePosixPath(member.name)
            assert member.isfile() and not path.is_absolute()
            assert path.parts[0] == 'webPaperWriting' and '..' not in path.parts
            assert not {'credentials', '__pycache__', 'audit'} & set(path.parts)
            assert 'instances/local/' not in member.name
        assert 'webPaperWriting/PROJECT_MEMORY.md' not in names
        for name in ('README.md', 'LICENSE', 'NOTICE', '.gitignore',
                     'management/public_source.py', 'skills/paper-editor/SKILL.md'):
            assert 'webPaperWriting/' + name in names
        root = Path(public_source.__file__).resolve().parents[1]
        assert archive.extractfile('webPaperWriting/README.md').read() == public_source.assets(root)['README.md'].read_bytes()


def test_public_source_requires_absolute_output_and_preserves_existing_file(tmp_path):
    with pytest.raises(ValueError, match='absolute'):
        public_source.write_candidate('relative.tar.gz')
    output = tmp_path / 'existing.tar.gz'
    output.write_bytes(b'existing output')
    with pytest.raises(FileExistsError):
        public_source.write_candidate(output)
    assert output.read_bytes() == b'existing output'


def test_wheel_data_files_include_every_skill_member_at_its_original_relative_path():
    root = Path(public_source.__file__).resolve().parents[1]
    metadata_path = root / 'distribution/pyproject.toml'
    if not metadata_path.exists():
        metadata_path = root / 'pyproject.toml'
    metadata = tomllib.loads(metadata_path.read_text())
    data_files = metadata['tool']['setuptools']['data-files']
    prefix = 'share/webPaperWriting/skills/paper-editor/'
    packaged = {}
    for destination, patterns in data_files.items():
        for pattern in patterns:
            for source in root.glob(pattern):
                target = destination + '/' + source.name
                if target.startswith(prefix):
                    relative = target[len(prefix):]
                    assert relative not in packaged, 'Duplicate wheel skill destination'
                    packaged[relative] = public_source.paper_editor_package.digest(source)
    assert packaged == public_source.paper_editor_package.source_manifest()['files']

def test_public_export_keeps_first_release_interfaces_and_current_cli():
    root = Path(public_source.__file__).resolve().parents[1]
    tree = public_source.source_contents(root)
    for name in (
        'docs/AI_ONBOARDING.md', 'docs/INSTALL.md', 'docs/COMPATIBILITY.md',
        '.github/workflows/fixture-checks.yml', 'integrations/mcp/tools.schema.json',
        'paper-studio/paper_studio/demo.py', 'management/paper_project.py',
        'management/paper_submission_check.py', 'tests/test_demo.py',
        'tests/test_public_portability.py',
    ):
        assert name in tree
    metadata = tomllib.loads(tree['pyproject.toml'].decode())
    from paper_studio import __version__
    assert metadata['project']['version'] == __version__
    scripts = metadata['project']['scripts']
    assert scripts['paper-demo'] == 'paper_studio.demo:main'
    assert scripts['paper-project'] == 'management.paper_project:main'
    assert scripts['paper-submission-check'] == 'management.paper_submission_check:main'
    import json
    from paper_studio.contracts import TOOLS
    catalog = json.loads(tree['integrations/mcp/tools.schema.json'])
    assert catalog['software_version'] == __version__
    assert {tool['name'] for tool in catalog['tools']} == {tool['name'] for tool in TOOLS}
    assert public_source.scan_members(tree) == []


def test_public_scan_rejects_private_inputs_without_echoing_matches():
    secret = 'sk-' + 'Z' * 30
    private_drive = 'https://drive.google.com/' + 'file/d/' + 'C' * 28 + '/view'
    rows = public_source.scan_members({
        'note.md': ('credential ' + secret + '\n' + private_drive).encode(),
        'instances/local/session.json': b'{}',
    })
    assert {row['category'] for row in rows} == {
        'credential', 'private-drive', 'private-or-unsafe-member',
    }
    assert secret not in str(rows)
    assert private_drive not in str(rows)


def test_public_skill_adaptation_retains_internal_source_and_generic_references():
    private_drive = 'https://drive.google.com/' + 'drive/folders/' + 'C' * 28
    raw = ('# Figure rules\n[private reference](' + private_drive + ')\nKeep figure provenance.\n').encode()
    cleaned = public_source.public_bytes('skills/paper-editor/references/figure.md', raw)
    assert private_drive.encode() not in cleaned
    assert b'Keep figure provenance.' in cleaned
    assert private_drive.encode() in raw
    assert public_source.public_bytes('ordinary.txt', raw) == raw


def test_final_archive_scan_inspects_the_actual_package(tmp_path):
    import zipfile
    wheel = tmp_path / 'candidate.whl'
    with zipfile.ZipFile(wheel, 'w') as archive:
        archive.writestr('package/example.py', 'PUBLIC = True\n')
    assert public_source.scan_archive(wheel)['findings'] == []
    with zipfile.ZipFile(wheel, 'a') as archive:
        archive.writestr('package/private.pem', 'private test fixture')
    assert public_source.scan_archive(wheel)['findings'][0]['category'] == 'private-or-unsafe-member'

def test_public_markdown_links_resolve_within_the_export():
    import posixpath
    import re
    from urllib.parse import unquote
    root = Path(public_source.__file__).resolve().parents[1]
    tree = public_source.source_contents(root)
    unresolved = []
    for name, raw in tree.items():
        if not name.endswith('.md'):
            continue
        for target in re.findall(r'\]\(([^)\s]+)\)', raw.decode('utf-8')):
            if ':' in target or target.startswith(('#', '/')):
                continue
            relative = unquote(target.split('#', 1)[0])
            destination = posixpath.normpath(posixpath.join(posixpath.dirname(name), relative))
            if destination not in tree and not any(path.startswith(destination + '/') for path in tree):
                unresolved.append((name, destination))
    assert not unresolved


def test_public_text_bytes_match_git_line_endings_and_preserve_pinned_assets():
    raw = b'first\r\nsecond\r\n'
    for name in ('skills/paper-editor/references/example.md', 'management/example.py',
                 'docs/example.md', 'integrations/mcp/stdio-project.json'):
        assert public_source.public_bytes(name, raw) == b'first\nsecond\n'
    for name in (
        'paper-studio/paper_studio/gateway/preview_vendor/LICENSE',
        'skills/paper-editor/references/anti-defensive-writing.md',
        'skills/paper-editor/references/anti-defensive-writing-LICENSE.md',
    ):
        assert public_source.public_bytes(name, raw) == raw
