"""Real local inventory on isolated E-drive fixtures; no service/cloud writes."""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'paper-studio'))
from paper_studio.bootstrap import BootstrapError, initialize
from paper_studio.bootstrap.__main__ import main
from paper_studio.bootstrap import workspace as boot

BIB = '''@article{Hunter2007,
 title={Matplotlib: A 2D graphics environment},
 author={Hunter, J. D.}, year={2007},
 journal={Computing in Science \\& Engineering},
 doi={10.1109/MCSE.2007.55}
}
'''


@pytest.fixture
def project(tmp_path):
    root = tmp_path / 'Research'
    root.mkdir()
    (root / 'methods').mkdir()
    (root / 'methods/model.py').write_text('# synthetic test implementation\n', encoding='utf-8')
    (root / 'experiments').mkdir()
    (root / 'experiments/results.csv').write_text('x,y\n1,2\n', encoding='utf-8')
    (root / 'references.bib').write_text(BIB, encoding='utf-8')
    (root / 'main.tex').write_text('\\cite{Hunter2007}\n% \\cite{IgnoreComment}\n', encoding='utf-8')
    (root / '.env').write_text('PRIVATE=never-index', encoding='utf-8')
    yield root

def load(root):
    return json.loads((root / 'PaperWriting/sync/manifest.json').read_text(encoding='utf-8'))['bootstrap']


def tree_hashes(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


def test_first_initialization_full_contract_real_hashes_and_no_source_copy(project):
    before = tree_hashes(project)
    result = initialize(str(project), 'fixture-paper', project_name='Fixture research')
    paper = project / 'PaperWriting'
    assert 'project_literature' in (paper / 'HANDOFF.md').read_text(encoding='utf-8')
    assert result['registration_performed'] is False and result['cloud_operations'] == 0
    assert result['source_copy_count'] == 0 and result['source_count'] == 4
    value = json.loads((paper / 'PROJECT.yaml').read_text(encoding='utf-8'))
    expected = {'project_name', 'project_slug', 'project_id', 'original_project_root', 'paper_writing_root',
                'tunnel_id', 'tunnel_alias', 'gateway_profile', 'runner', 'target_venue',
                'current_manuscript_version', 'writable_scopes', 'readonly_scopes', 'zotero_library_id',
                'zotero_collection_key', 'drive_project_folder_id', 'drive_knowledge_root_id', 'skill_contract_version'}
    assert expected <= set(value)
    for key in ['tunnel_id', 'runner', 'zotero_library_id', 'drive_project_folder_id', 'drive_knowledge_root_id']:
        assert value[key] is None
    assert value['policy_enforcement_status'] == 'not_registered'
    manifest = load(project)
    assert len(manifest['sources']) == 4
    for row in manifest['sources']:
        assert row['sha256'] == before[row['source_path']]
        assert row['validation_status'] == 'verified_inventory'
        assert row['scientific_status'] == 'unverified'
        assert row['claim'] is None and row['statistics_scope'] is None
        assert not (paper / row['source_path']).is_file()
    assert all((project / rel).read_bytes() for rel in before)
    refs = json.loads((paper / 'references/reference_index.json').read_text(encoding='utf-8'))
    assert refs['verification'] == 'local_parse_only_no_zotero_or_fulltext_access'
    assert refs['entries'][0]['project_citation_key'] == 'Hunter2007'
    assert refs['entries'][0]['doi'] == '10.1109/mcse.2007.55'
    assert refs['entries'][0]['zotero_item_key'] is None
    assert refs['entries'][0]['attachment_available'] is None
    assert [r['project_citation_key'] for r in refs['citations']] == ['Hunter2007']
    assert not any('IgnoreComment' in str(gap) for gap in result['gaps'])


def test_new_handoff_defaults_to_longchain_and_waits_for_actual_directory(project):
    initialize(str(project), 'fixture-paper')
    paper = project / 'PaperWriting'
    handoff = (paper / 'HANDOFF.md').read_text(encoding='utf-8')
    assert '用户制定、归档或接管跨阶段科研方案时，默认采用长链 Drive 协作' in handoff
    assert '优先沿用本工程已登记目录' in handoff
    assert '缺少目录时，由 Codex 根据作者提供的信息补齐实际入口' in handoff
    assert all(name in handoff for name in ['`CURRENT.json`', '`HANDOFF.md`', '完整执行协议', 'SHA-256'])
    assert '尚未提供目录时保留待配置状态' in handoff
    assert '协议指定的关键阶段联系已确认的 Chat 审查' in handoff
    assert '上传并读回后再刷新 Drive 当前索引' in handoff
    assert '核心结论、关键取舍、下一步和已核 Drive 入口' in handoff
    assert 'drive/folders/' not in handoff
    assert not (paper / 'CURRENT.json').exists()
    assert not list(paper.rglob('LONGCHAIN_PROTOCOL*'))
    assert json.loads((paper / 'PROJECT.yaml').read_text(encoding='utf-8'))['drive_project_folder_id'] is None


def test_reinitialization_preserves_author_longchain_handoff_exactly(project):
    initialize(str(project), 'fixture-paper')
    paper = project / 'PaperWriting'
    handoff = paper / 'HANDOFF.md'
    author = ('# 作者科研交接\r\n\r\n'
              '长链目录由作者保存在本工程的独立记录中。\r\n'
              '当前阶段等待审查，保留原始协议和预算决定。\r\n').encode('utf-8')
    handoff.write_bytes(author)
    before = tree_hashes(paper)
    result = initialize(str(project), 'fixture-paper')
    assert handoff.read_bytes() == author
    assert 'HANDOFF.md' in result['preserved']
    assert tree_hashes(paper) == before


def test_new_project_shares_review_standard_and_preserves_author_entrypoints(project):
    from paper_studio.drive.review_standard import describe
    initialize(str(project), 'fixture-paper')
    paper = project / 'PaperWriting'
    standard = describe()
    for name in ['AGENTS.md', 'HANDOFF.md']:
        assert standard['agent_guidance'] in (paper / name).read_text(encoding='utf-8')
    assert 'review_delivery' in (paper / 'CHAT_POLISH_PROMPT.md').read_text(encoding='utf-8')
    assert not (project / 'AGENTS.md').exists()
    authored = {}
    for name in ['AGENTS.md', 'HANDOFF.md', 'CHAT_POLISH_PROMPT.md']:
        data = ('# Author entry ' + name + '\r\nCurrent manually accepted instructions.\r\n').encode()
        (paper / name).write_bytes(data)
        authored[name] = data
    before = tree_hashes(paper)
    result = initialize(str(project), 'fixture-paper')
    assert set(authored) <= set(result['preserved'])
    assert all((paper / name).read_bytes() == data for name, data in authored.items())
    assert tree_hashes(paper) == before


def test_strict_repeat_is_byte_identical(project):
    initialize(str(project), 'fixture-paper')
    before = tree_hashes(project)
    second = initialize(str(project), 'fixture-paper')
    assert second['created'] == [] and second['updated'] == []
    assert tree_hashes(project) == before
    assert not (project / 'PaperWriting/sync/paper-editor-map.json').exists()


def test_incremental_source_changes_update_only_owned_indexes(project):
    initialize(str(project), 'fixture-paper')
    paper = project / 'PaperWriting'
    protected = {rel: (paper / rel).read_bytes() for rel in ['PROJECT.yaml', 'HANDOFF.md', 'PROJECT_STATE.json']}
    previous = load(project)
    (project / 'experiments/results.csv').write_text('x,y\n1,3\n', encoding='utf-8')
    result = initialize(str(project), 'fixture-paper')
    assert 'materials/evidence_registry.csv' in result['updated']
    assert 'sync/manifest.json' in result['updated']
    assert load(project)['scan_revision'] != previous['scan_revision']
    for rel, raw in protected.items():
        assert (paper / rel).read_bytes() == raw
    third = initialize(str(project), 'fixture-paper')
    assert third['updated'] == []


def test_existing_paperwrite_maps_without_moving_or_overwriting(project):
    paper = project / 'PaperWrite'
    (paper / 'v0.01/builds/b001').mkdir(parents=True)
    (paper / 'v0.01/main.tex').write_text('Existing paper \\cite{Hunter2007}', encoding='utf-8')
    (paper / 'v0.01/builds/b001/main.pdf').write_bytes(b'frozen fixture pdf')
    (paper / 'materials').mkdir()
    (paper / 'materials/evidence_registry.csv').write_text('manual,confirmed\nfact,1\n', encoding='utf-8')
    (paper / 'PROJECT.yaml').write_text('schema: legacy.fixture\nproject_id: fixture-paper\nworkspace_version: v0.01\npaths:\n  manuscript: v0.01\n  figures: v0.01/figures\n  reviews: v0.01/reviews\n  builds: v0.01/builds\n', encoding='utf-8')
    (paper / 'HANDOFF.md').write_text('Human confirmed facts remain authoritative.\n', encoding='utf-8')
    before = tree_hashes(paper)
    result = initialize(str(project), 'fixture-paper')
    assert result['paper_writing_root'] == str(paper)
    assert result['manuscript_dir'] == 'v0.01'
    assert result['contract_path'] == 'sync/paper-editor-map.json'
    assert not (project / 'PaperWriting').exists()
    for rel, value in before.items():
        assert hashlib.sha256((paper / rel).read_bytes()).hexdigest() == value
    mapping = json.loads((paper / 'sync/paper-editor-map.json').read_text(encoding='utf-8'))
    assert mapping['logical_paths']['figures'] == 'v0.01/figures'
    assert mapping['logical_paths']['builds'] == 'v0.01/builds'
    assert not (paper / 'figures').exists()
    assert any(g['code'] == 'MANUAL_INDEX_PRESERVED' for g in result['gaps'])
    second = initialize(str(project), 'fixture-paper')
    assert second['updated'] == []


def test_existing_accepted_state_is_never_reset(project):
    initialize(str(project), 'fixture-paper')
    path = project / 'PaperWriting/PROJECT_STATE.json'
    value = json.loads(path.read_text(encoding='utf-8'))
    value['current_task'] = 'Human confirmed manuscript editing'
    value['issues'] = ['A real existing issue']
    path.write_text(json.dumps(value))
    before = path.read_bytes()
    initialize(str(project), 'fixture-paper')
    assert path.read_bytes() == before


def test_new_state_works_with_actual_research_state_contract(project):
    initialize(str(project), 'fixture-paper')
    from paper_studio.research_state import dispatch
    paper = project / 'PaperWriting'
    cfg = {'project_id': 'fixture-paper', 'project_root': str(paper), 'research_state_path': 'PROJECT_STATE.json',
           'manuscript_roots': ['manuscript'], 'writable_roots': ['manuscript'], 'readonly_roots': ['materials', 'builds']}
    result = dispatch(cfg, {'project_id': 'fixture-paper'})
    assert result['status'] == 'read'
    assert result['scientific_acceptance_verified'] is False
    assert result['state']['accepted_fact_sources'] == []


def test_manually_edited_index_and_manifest_extensions_are_preserved(project):
    initialize(str(project), 'fixture-paper')
    paper = project / 'PaperWriting'
    index = paper / 'references/reference_index.json'
    index.write_text('{"hand_written":true}\n')
    manifest = paper / 'sync/manifest.json'
    value = json.loads(manifest.read_text(encoding='utf-8'))
    value['drive'] = {'confirmed_file_id': 'fixture-cloud-not-accessed'}
    manifest.write_text(json.dumps(value))
    (project / 'references.bib').write_text(BIB.replace('Hunter2007', 'Other2007'))
    result = initialize(str(project), 'fixture-paper')
    assert index.read_text(encoding='utf-8') == '{"hand_written":true}\n'
    assert json.loads(manifest.read_text(encoding='utf-8'))['drive'] == value['drive']
    assert any(g['code'] == 'MANUAL_INDEX_PRESERVED' and g['path'] == 'references/reference_index.json' for g in result['gaps'])


def test_large_material_only_referenced_and_hash_limit_is_explicit(project):
    (project / 'raw').mkdir()
    large = project / 'raw/data.bin'
    large.write_bytes(b'fixture-data' * 100000)
    result = initialize(str(project), 'fixture-paper', max_hash_bytes=1024)
    record = next(row for row in load(project)['sources'] if row['source_path'] == 'raw/data.bin')
    assert record['sha256'] is None and record['validation_status'] == 'not_hashed_size_limit'
    assert any(g['code'] == 'SOURCE_HASH_SIZE_LIMIT' for g in result['gaps'])
    assert not (project / 'PaperWriting/raw/data.bin').exists()
    initialize(str(project), 'fixture-paper', max_hash_bytes=large.stat().st_size)
    record = next(row for row in load(project)['sources'] if row['source_path'] == 'raw/data.bin')
    assert record['sha256'] == hashlib.sha256(large.read_bytes()).hexdigest()


def test_private_files_and_linked_material_are_not_read(project):
    secret = project / 'credentials.json'
    secret.write_text('never export private credentials')
    linked = project / 'other-project-link.txt'
    outside = project.parent / 'other-project-fixture.txt'
    outside.write_text('isolated external fixture, never inventoried')
    linked.symlink_to(outside)
    result = initialize(str(project), 'fixture-paper')
    paths = [row['source_path'] for row in load(project)['sources']]
    assert 'credentials.json' not in paths and '.env' not in paths and linked.name not in paths
    assert any(g['code'] == 'SOURCE_UNREADABLE_OR_UNSTABLE' and g['source_path'] == linked.name for g in result['gaps'])


def test_duplicate_doi_key_and_missing_citations_are_reported_without_zotero(project):
    (project / 'more.bib').write_text(BIB.replace('Hunter2007', 'HunterAlias') + BIB.replace('A 2D graphics environment', 'Conflicting local title'))
    (project / 'main.tex').write_text('\\cite{Missing2026, Hunter2007}')
    result = initialize(str(project), 'fixture-paper')
    codes = {g['code'] for g in result['gaps']}
    assert {'DOI_DUPLICATE', 'CITATION_KEY_DUPLICATE', 'CITATION_NOT_INDEXED', 'ZOTERO_BINDING_NOT_VERIFIED'} <= codes
    assert next(g for g in result['gaps'] if g['code'] == 'CITATION_KEY_DUPLICATE')['metadata_conflict'] is True


def test_true_git_worktree_is_inspected_without_commit(project):
    subprocess.run(['git', 'init', '--quiet', str(project)], check=True)
    subprocess.run(['git', '-C', str(project), 'add', 'methods/model.py'], check=True)
    initialize(str(project), 'fixture-paper')
    git = load(project)['git']
    assert git['head'] is None and git['tracked_worktree_dirty'] is True
    assert git['scientific_acceptance'] == 'not_assessed'


def test_source_selection_is_explicit_and_incremental(project):
    initialize(str(project), 'fixture-paper', sources=['methods', 'references.bib'])
    assert {r['source_path'] for r in load(project)['sources']} == {'methods/model.py', 'references.bib'}


def test_current_tunnel_registry_display_never_calls_or_rebinds(project):
    registry = project.parent / 'tunnels.json'
    registry.write_text(json.dumps({'tunnels': [
        {'tunnel_id': 'available', 'aliases': [{'alias': 'fixture1', 'credential': 'do-not-print'}],
         'state': 'offline', 'binding_state': 'unbound', 'unbound_verified': True,
         'shared_key_permission': {'use_permission': 'VERIFIED_READONLY_INTROSPECTION'}},
        {'tunnel_id': 'offline-bound', 'state': 'offline', 'binding_state': 'bound', 'registered_projects': [{'project_id': 'old-project'}]},
        {'tunnel_id': 'current', 'state': 'online', 'binding_state': 'bound', 'registered_projects': [{'project_id': 'fixture-paper'}]},
        {'tunnel_id': 'offline-unknown', 'state': 'offline', 'binding_state': 'UNKNOWN'},
    ]}))
    result = initialize(str(project), 'fixture-paper', tunnel_registry=str(registry))
    tunnels = result['tunnels']
    assert [r['tunnel_id'] for r in tunnels['unbound_available']] == ['available']
    assert [r['tunnel_id'] for r in tunnels['offline_bound']] == ['offline-bound']
    assert [r['tunnel_id'] for r in tunnels['current_project']] == ['current']
    assert [r['tunnel_id'] for r in tunnels['unknown']] == ['offline-unknown']
    assert 'do-not-print' not in json.dumps(result)
    assert tunnels['status'] == 'local_registry_only_not_live_verified'


@pytest.mark.parametrize('kw,code', [
    ({'project_id': '../other'}, 'BOOTSTRAP_ID_INVALID'),
    ({'manuscript_dir': '../escape'}, 'BOOTSTRAP_PATH_INVALID'),
    ({'manuscript_dir': 'materials/writable'}, 'BOOTSTRAP_MAPPING_INVALID'),
    ({'sources': ['../other']}, 'BOOTSTRAP_PATH_INVALID'),
    ({'max_files': 0}, 'BOOTSTRAP_LIMIT_INVALID'),
])
def test_unsafe_inputs_rejected_before_workspace_creation(project, kw, code):
    args = {'project_root': str(project), 'project_id': 'fixture-paper', **kw}
    with pytest.raises(BootstrapError) as error:
        initialize(**args)
    assert error.value.code == code
    assert not (project / 'PaperWriting').exists()


def test_both_paper_roots_require_explicit_mapping(project):
    (project / 'PaperWrite').mkdir()
    (project / 'PaperWriting').mkdir()
    with pytest.raises(BootstrapError) as error:
        initialize(str(project), 'fixture-paper')
    assert error.value.code == 'BOOTSTRAP_MAPPING_REQUIRED'


def test_project_identity_mismatch_preserves_every_existing_file(project):
    paper = project / 'PaperWrite'
    paper.mkdir()
    (paper / 'PROJECT.yaml').write_text('{"project_id":"other"}')
    before = tree_hashes(project)
    with pytest.raises(BootstrapError) as error:
        initialize(str(project), 'fixture-paper')
    assert error.value.code == 'BOOTSTRAP_PROJECT_MISMATCH'
    assert tree_hashes(project) == before


def test_explicit_external_legacy_mapping_and_root_traversal_guard(project):
    paper = project.parent / 'ExistingPaper'
    result = initialize(str(project), 'fixture-paper', paper_root=str(paper))
    assert result['paper_writing_root'] == str(paper)
    assert not (project / 'PaperWriting').exists()
    with pytest.raises(BootstrapError):
        initialize(str(project), 'fixture-paper', paper_root=str(project.parent))


def test_busy_lock_never_overwrites_history(project):
    paper = project / 'PaperWriting'
    paper.mkdir()
    lock = paper / '.paper-editor-bootstrap.lock'
    lock.write_text('interrupted fixture')
    with pytest.raises(BootstrapError) as error:
        initialize(str(project), 'fixture-paper')
    assert error.value.code == 'BOOTSTRAP_BUSY'
    assert lock.read_text(encoding='utf-8') == 'interrupted fixture'


def test_public_cli_performs_real_fixture_initialization(project, capsys):
    assert main(['--project-root', str(project), '--project-id', 'fixture-paper']) == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply['ok'] is True and (project / 'PaperWriting/HANDOFF.md').exists()


def test_direct_script_entrypoint_works_without_pythonpath(project):
    script = Path(boot.__file__).with_name('__main__.py')
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    reply = subprocess.run([sys.executable, str(script), '--project-root', str(project), '--project-id', 'fixture-paper'],
                           capture_output=True, text=True, check=True, env=env, cwd=project)
    assert json.loads(reply.stdout)['ok'] is True


def test_explicit_private_subdirectory_cannot_bypass_exclusions(project):
    secret = project / 'credentials'
    secret.mkdir()
    (secret / 'otherwise-ordinary.json').write_text('private')
    initialize(str(project), 'fixture-paper', sources=['credentials/otherwise-ordinary.json'])
    assert load(project)['sources'] == []
    assert any(g['code'] == 'SOURCE_PRIVATE_PATH_EXCLUDED' for g in load(project)['gaps'])


@pytest.fixture
def scoped_gateway(project, monkeypatch):
    from paper_studio.gateway.main import Gateway
    paper = project / 'PaperWriting'
    (paper / 'manuscript').mkdir(parents=True)
    base = project.parent

    def config_entry(name, root):
        artifact, state = base / (name + '-artifacts'), base / (name + '-state')
        artifact.mkdir()
        state.mkdir()
        return {'project_id': name, 'project_root': str(root), 'artifact_root': str(artifact),
                'state_root': str(state), 'native_project': name + '-source', 'native_artifact_project': name + '-artifact',
                'writable_roots': ['manuscript'], 'readonly_roots': ['materials', 'manuscript/builds'],
                'manuscript_roots': ['manuscript']}

    old_root = base / 'old-research'
    old_root.mkdir()
    primary = config_entry('old-project', old_root)
    selected = config_entry('fixture-paper', paper)
    selected['zotero_readonly'] = {'helper_path': str(base / 'zotero.py'), 'helper_sha256': 'a' * 64,
                                  'items': {'Hunter2007': {'doi': '10.1109/MCSE.2007.55'}}, 'collection_keys': ['COLLECT1']}
    cfg_path = base / 'gateway.json'
    cfg = {**primary, 'schema_version': 1, 'software_id': 'webcodex-paper-studio',
           'instance_id': 'fixture-instance', 'client_id': 'fixture-runner', 'projects': [selected]}
    cfg_path.write_text(json.dumps(cfg))
    calls = []
    failures = {}

    def gateway_call(self, config, name, args):
        from paper_studio.contracts import validate, BY_NAME
        validate(args, BY_NAME[name]['inputSchema'])
        assert args['project_id'] == 'fixture-paper'
        assert name in {'paper_zotero_read', 'paper_zotero_verify_citations'}
        assert not {'authorized', 'item_key', 'output', 'base_url'} & set(args)
        calls.append((name, dict(args)))
        action = args.get('action', 'verify_citations')
        if action in failures:
            value = failures[action]
            if isinstance(value, Exception):
                raise value
            return value
        identity = {'citation_key': 'Hunter2007', 'doi': '10.1109/mcse.2007.55', 'zotero_item_key': 'ITEM0001',
                    'library_citation_keys': [{'value': 'HunterNative', 'source': 'data.citationKey'}]}
        common = {'project_id': 'fixture-paper', 'read_only': True, 'status': 'found'}
        if action == 'search':
            return {**common, 'results': [{'status': 'found', **identity}]}
        if action == 'item':
            return {**common, **identity, 'notes': 'PRIVATE-NOTE', 'path': 'PRIVATE-PATH'}
        if action == 'collections':
            return {**common, 'citation_key': 'Hunter2007', 'collections': [{'key': 'COLLECT1', 'name': 'Approved project collection'}]}
        if action == 'attachments':
            return {**common, 'citation_key': 'Hunter2007', 'attachments': [
                {'key': 'ATTACH01', 'availability': 'metadata_only', 'local_bytes_verified': False,
                 'path': 'PRIVATE-PATH', 'notes': 'PRIVATE-NOTE', 'url': 'PRIVATE-URL'}]}
        assert name == 'paper_zotero_verify_citations'
        return {'project_id': 'fixture-paper', 'bibliographic_status': 'verified', 'claim_support': 'unverified',
                'library_modified': False, 'fulltext_read': False, 'applied': False,
                'pre_sha256': hashlib.sha256((paper / args['bib_path']).read_bytes()).hexdigest(),
                'checked_tex_paths': [{'path': rel, 'sha256': hashlib.sha256((paper / rel).read_bytes()).hexdigest()}
                                      for rel in args['tex_paths']]}

    monkeypatch.setattr(Gateway, '_call_locked', gateway_call)
    return cfg_path, cfg, calls, failures


def test_optional_scoped_gateway_reads_identity_without_attachment_bytes(project, scoped_gateway):
    cfg_path, cfg, calls, failures = scoped_gateway
    before = cfg_path.read_bytes()
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    index = json.loads((project / 'PaperWriting/references/reference_index.json').read_text(encoding='utf-8'))
    entry = index['entries'][0]
    assert index['verification'] == 'local_parse_with_optional_scoped_readonly_zotero_observations_no_fulltext_access'
    assert entry['project_citation_key'] == 'Hunter2007'
    assert entry['zotero_item_key'] == 'ITEM0001'
    assert entry['zotero_collection_key'] == 'COLLECT1'
    assert entry['library_citation_keys'] == [{'value': 'HunterNative', 'source': 'data.citationKey'}]
    assert entry['zotero_verified'] is True and entry['claim_support'] == 'unverified'
    assert entry['attachment_available'] is None and entry['attachment_metadata_present'] is True
    assert entry['attachment_local_bytes_verified'] is False
    assert [args['action'] for name, args in calls] == ['search', 'item', 'collections', 'attachments']
    assert index['zotero']['verification'][0]['status'] == 'not_run'
    assert cfg_path.read_bytes() == before
    serialized = json.dumps(index) + json.dumps(result)
    assert all(value not in serialized for value in ['PRIVATE-NOTE', 'PRIVATE-PATH', 'PRIVATE-URL'])
    second = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert second['updated'] == []


def test_registered_manuscript_reuses_real_verify_schema(project, scoped_gateway):
    cfg_path, cfg, calls, failures = scoped_gateway
    paper = project / 'PaperWriting'
    (paper / 'manuscript/references.bib').write_text(BIB)
    (paper / 'manuscript/main.tex').write_text('\\cite{Hunter2007}')
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    verified = [args for name, args in calls if name == 'paper_zotero_verify_citations']
    assert verified == [{'project_id': 'fixture-paper', 'bib_path': 'manuscript/references.bib', 'tex_paths': ['manuscript/main.tex']}]
    assert result['zotero']['verification'][0]['status'] == 'verified'
    assert result['zotero']['claim_support'] == 'unverified'
    assert result['zotero']['attachment_bytes_read'] is False


@pytest.mark.parametrize('change,code', [
    ('unknown_project', 'PROJECT_DENIED'), ('wrong_root', 'BOOTSTRAP_GATEWAY_ROOT_MISMATCH'),
    ('no_scope', 'ZOTERO_NOT_CONFIGURED'),
])
def test_gateway_identity_scope_mismatch_rejected_before_writes(project, scoped_gateway, change, code):
    cfg_path, cfg, calls, failures = scoped_gateway
    if change == 'unknown_project':
        cfg['projects'][0]['project_id'] = 'different-project'
    elif change == 'wrong_root':
        other = project.parent / 'another-paper'
        other.mkdir()
        cfg['projects'][0]['project_root'] = str(other)
    else:
        cfg['projects'][0].pop('zotero_readonly')
        # A primary project's authorization must not be inherited by this one.
        cfg['zotero_readonly'] = {'helper_path': str(project.parent / 'zotero.py'), 'helper_sha256': 'a' * 64,
                                'items': {'Hunter2007': {'doi': '10.1109/MCSE.2007.55'}}}
    cfg_path.write_text(json.dumps(cfg))
    before = tree_hashes(project)
    with pytest.raises(BootstrapError) as error:
        initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert error.value.code == code
    assert tree_hashes(project) == before and calls == []


def test_unapproved_local_citation_or_doi_cannot_use_other_project_scope(project, scoped_gateway):
    cfg_path, cfg, calls, failures = scoped_gateway
    (project / 'references.bib').write_text(BIB.replace('10.1109/MCSE.2007.55', '10.1234/unapproved'))
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert calls == []
    assert any(g['code'] == 'ZOTERO_SCOPE_DENIED' for g in result['gaps'])
    entry = json.loads((project / 'PaperWriting/references/reference_index.json').read_text(encoding='utf-8'))['entries'][0]
    assert entry['zotero_verified'] is False and entry['zotero_item_key'] is None


def test_gateway_network_failure_records_safe_real_code_and_downgrades_old_success(project, scoped_gateway):
    from paper_studio.security.policy import StudioError
    cfg_path, cfg, calls, failures = scoped_gateway
    initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    failures['item'] = StudioError('ZOTERO_TIMEOUT', 'PRIVATE-PATH PRIVATE-NOTE', private='PRIVATE-TOKEN')
    calls.clear()
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    index = json.loads((project / 'PaperWriting/references/reference_index.json').read_text(encoding='utf-8'))
    assert index['entries'][0]['zotero_verified'] is False
    assert index['entries'][0]['zotero_item_key'] is None
    assert index['entries'][0]['zotero_errors'] == [{'action': 'item', 'code': 'ZOTERO_TIMEOUT'}]
    assert result['zotero']['status'] == 'read_incomplete'
    assert [args['action'] for name, args in calls] == ['search', 'item']
    assert 'PRIVATE-' not in json.dumps(result) + json.dumps(index)


def test_gateway_notfound_is_preserved_and_not_promoted(project, scoped_gateway):
    cfg_path, cfg, calls, failures = scoped_gateway
    failures['search'] = {'project_id': 'fixture-paper', 'read_only': True, 'status': 'not_found', 'results': []}
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    index = json.loads((project / 'PaperWriting/references/reference_index.json').read_text(encoding='utf-8'))
    assert index['entries'][0]['zotero_read_status'] == 'not_found'
    assert index['entries'][0]['zotero_verified'] is False
    assert len(calls) == 1


def test_gateway_manual_index_is_never_overwritten_even_on_failure(project, scoped_gateway):
    cfg_path, cfg, calls, failures = scoped_gateway
    initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    path = project / 'PaperWriting/references/reference_index.json'
    path.write_text('{"manual":"preserve"}')
    failures['search'] = RuntimeError('PRIVATE-PATH')
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert path.read_text(encoding='utf-8') == '{"manual":"preserve"}'
    assert result['zotero']['errors'][0]['code'] == 'ZOTERO_GATEWAY_READ_FAILED'
    assert any(g['code'] == 'MANUAL_INDEX_PRESERVED' for g in result['gaps'])


def test_gateway_unapproved_collection_and_wrong_project_response_fail_closed(project, scoped_gateway):
    cfg_path, cfg, calls, failures = scoped_gateway
    failures['collections'] = {'project_id': 'fixture-paper', 'read_only': True, 'status': 'found',
                               'citation_key': 'Hunter2007', 'collections': [{'key': 'OTHER001', 'name': 'PRIVATE-NAME'}]}
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert result['zotero']['errors'][0]['code'] == 'ZOTERO_SCOPE_DENIED'
    assert 'PRIVATE-NAME' not in json.dumps(result)
    failures.clear()
    failures['item'] = {'project_id': 'different-project', 'read_only': True, 'status': 'found'}
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert result['zotero']['errors'][0]['code'] == 'ZOTERO_SCOPE_DENIED'


def test_gateway_configuration_change_blocks_next_read(project, scoped_gateway, monkeypatch):
    from paper_studio.gateway.main import Gateway
    cfg_path, cfg, calls, failures = scoped_gateway
    original = Gateway._call_locked
    def changed(self, config, name, args):
        result = original(self, config, name, args)
        cfg['instance_id'] = 'externally-changed-fixture'
        cfg_path.write_text(json.dumps(cfg))
        return result
    monkeypatch.setattr(Gateway, '_call_locked', changed)
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert result['zotero']['errors'][0]['code'] == 'BOOTSTRAP_GATEWAY_CONFIG_CHANGED'
    assert len(calls) == 1


def test_readonly_budget_stops_without_another_gateway_call(project, scoped_gateway, monkeypatch):
    import types
    from paper_studio.bootstrap import zotero_index
    cfg_path, cfg, calls, failures = scoped_gateway
    ticks = iter([0, 0, 100])
    monkeypatch.setattr(zotero_index, 'time', types.SimpleNamespace(monotonic=lambda: next(ticks, 100)))
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert result['zotero']['errors'][0]['code'] == 'ZOTERO_BOOTSTRAP_BUDGET'
    assert len(calls) == 1


def test_verify_changed_source_hash_is_not_accepted(project, scoped_gateway):
    cfg_path, cfg, calls, failures = scoped_gateway
    paper = project / 'PaperWriting'
    (paper / 'manuscript/references.bib').write_text(BIB)
    (paper / 'manuscript/main.tex').write_text('\\cite{Hunter2007}')
    failures['verify_citations'] = {'project_id': 'fixture-paper', 'library_modified': False, 'fulltext_read': False,
                                   'applied': False, 'bibliographic_status': 'verified', 'pre_sha256': '0' * 64,
                                   'checked_tex_paths': []}
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert result['zotero']['errors'][0]['code'] == 'BOOTSTRAP_SOURCE_CHANGED'
    index = json.loads((paper / 'references/reference_index.json').read_text(encoding='utf-8'))
    assert all(row['zotero_verified'] is False for row in index['entries'])


def test_scoped_reader_cannot_invoke_write_or_other_project(project, scoped_gateway):
    from paper_studio.bootstrap.zotero_index import prepare
    cfg_path, cfg, calls, failures = scoped_gateway
    reader = prepare(str(cfg_path), 'fixture-paper', project / 'PaperWriting')
    for name, args in [
        ('paper_zotero_add_reference', {'project_id': 'fixture-paper'}),
        ('paper_zotero_read', {'project_id': 'fixture-paper', 'action': 'import'}),
        ('paper_zotero_read', {'project_id': 'old-project', 'action': 'item', 'citation_key': 'Hunter2007'}),
    ]:
        with pytest.raises(BootstrapError):
            reader.call(name, args)
    assert calls == []


def test_empty_reference_inventory_does_not_claim_gateway_reads_completed(project, scoped_gateway):
    cfg_path, cfg, calls, failures = scoped_gateway
    (project / 'references.bib').unlink()
    result = initialize(str(project), 'fixture-paper', gateway_config=str(cfg_path))
    assert result['zotero']['status'] == 'no_indexed_references' and calls == []
    assert any(row['code'] == 'ZOTERO_NO_SCOPED_LOCAL_REFERENCES' for row in result['gaps'])


@pytest.mark.parametrize('returned_title',['Matplotlib: A 2D graphics environment','Wrong paper title'])
def test_pinned_non_doi_identity_is_supported_without_inventing_doi(project,scoped_gateway,returned_title):
    cfg_path,cfg,calls,failures=scoped_gateway
    key='Pinned2007';title='Matplotlib: A 2D graphics environment'
    cfg['projects'][0]['zotero_readonly']['items']={key:{'item_key':'ITEM0001','title':title}}
    cfg_path.write_text(json.dumps(cfg))
    (project/'references.bib').write_text(BIB.replace('Hunter2007',key).replace(' doi={10.1109/MCSE.2007.55}\n',''))
    (project/'main.tex').write_text('\\cite{'+key+'}')
    common={'project_id':'fixture-paper','read_only':True,'status':'found'}
    identity={'citation_key':key,'doi':'','title':returned_title,'zotero_item_key':'ITEM0001'}
    failures['search']={**common,'results':[{**identity,'status':'found'}]}
    failures['item']={**common,**identity,'library_citation_keys':[]}
    failures['collections']={**common,'citation_key':key,'collections':[]}
    failures['attachments']={**common,'citation_key':key,'attachments':[]}
    result=initialize(str(project),'fixture-paper',gateway_config=str(cfg_path))
    entry=json.loads((project/'PaperWriting/references/reference_index.json').read_text(encoding='utf-8'))['entries'][0]
    assert entry['doi'] is None
    assert calls[0][1]['query']==key
    if returned_title==title:
        assert entry['zotero_verified'] and entry['zotero_item_key']=='ITEM0001'
    else:
        assert not entry['zotero_verified'] and entry['zotero_read_status']=='identity_conflict'
