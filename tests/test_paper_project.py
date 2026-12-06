"""User lifecycle regressions, independent of accounts and production instances."""
from pathlib import Path
import json

import pytest

from management import paper_project as project
from paper_studio.binding.lifecycle import describe_binding, guard_request, transition
from paper_studio.security.policy import StudioError, encoded, load_config, sha
from paper_studio.writing_route import CHAT_WRITING_GUIDANCE


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    monkeypatch.setattr(project, 'toolchain_status', lambda *args: {'verification': 'fixture'})
    root = tmp_path / 'research'
    root.mkdir()
    (root / 'results.csv').write_text('sample,error\n1,0.2\n')
    result = project.setup(project_root=str(root), project_id='synthetic-paper',
                           state_root=str(tmp_path / 'private'), connection_name='我的论文')
    return root, result, Path(result['connection']['config_path'])


def test_setup_creates_private_draft_and_useful_handoff(prepared):
    root, result, config = prepared
    assert result['status'] == 'local_setup_prepared'
    assert result['connection']['status'] == 'draft_configuration'
    assert result['connection']['chat_verified'] is False
    assert result['next_action']['command'] == ['webcodex', 'environment', 'configure']
    assert result['gateway_command'] == ['paper-gateway', '--config', str(config)]
    assert '我的论文' in result['chat_prompt']
    assert 'synthetic-paper' in result['chat_prompt']
    assert 'project_literature' in result['chat_prompt']
    assert CHAT_WRITING_GUIDANCE in result['chat_prompt']
    assert 'expected_config_revision' in result['chat_prompt']
    assert 'paper_project_context.review_delivery' in result['chat_prompt']
    assert result['review_delivery']['primary'] == 'google_drive_preview'
    assert config.is_file()
    assert not config.is_relative_to(root / 'PaperWriting')
    cfg = load_config(config)
    assert cfg['pdf_preview'] == {'allow_completed_builds': True}
    assert not any(Path(path).exists() for path in cfg['credentials'].values())
    assert (root / 'results.csv').read_text() == 'sample,error\n1,0.2\n'


def test_repeat_setup_preserves_manual_files_and_configuration(prepared):
    root, result, config = prepared
    manuscript = root / 'PaperWriting/manuscript/author.tex'
    manuscript.write_text('Author text')
    before = config.read_bytes()
    second = project.setup(project_root=str(root), project_id='synthetic-paper',
                           state_root=str(config.parent), connection_name='我的论文')
    assert second['private_draft_created'] is False
    assert config.read_bytes() == before
    assert manuscript.read_text() == 'Author text'
    assert second['chat_prompt'] == result['chat_prompt']


def test_same_name_different_project_is_refused_before_source_change(prepared):
    root, _, config = prepared
    before = (root / 'results.csv').read_bytes()
    with pytest.raises(StudioError, match='different project'):
        project.setup(project_root=str(root), project_id='another-paper',
                      connection_config=str(config), connection_name='我的论文')
    assert (root / 'results.csv').read_bytes() == before


def test_bind_unbind_rebind_rotates_revision_and_preserves_history(prepared):
    root, _, config = prepared
    history = root / 'PaperWriting/builds/historical.pdf'
    history.write_bytes(b'historical bytes')
    first = project.change_binding(config, 'bound', operation_id='first-bind', authorized=True)
    cfg1 = load_config(config)
    assert first['status'] == 'bound'
    assert first['binding']['config_revision'] == cfg1['_config_revision']
    with pytest.raises(StudioError) as error:
        guard_request(cfg1, 'paper_edit_files', {'project_id': cfg1['project_id']})
    assert error.value.code == 'BINDING_REVISION_REQUIRED'
    guard_request(cfg1, 'paper_edit_files', {'expected_config_revision': cfg1['_config_revision']})
    guard_request(cfg1, 'paper_project_context', {'project_id': cfg1['project_id']})
    off = project.change_binding(config, 'unbound', operation_id='unbind', authorized=True,
                                 expected_revision=cfg1['_config_revision'])
    cfg2 = load_config(config)
    assert off['status'] == 'unbound'
    guard_request(cfg2, 'paper_runtime_status', {})
    for tool in ('paper_edit_files', 'paper_pdf_preview', 'paper_read_files', 'paper_tex_build_submit'):
        with pytest.raises(StudioError) as error:
            guard_request(cfg2, tool, {'expected_config_revision': cfg1['_config_revision']})
        assert error.value.code == 'PROJECT_UNBOUND'
    project.change_binding(config, 'bound', operation_id='second-bind', authorized=True)
    cfg3 = load_config(config)
    assert len({c['_config_revision'] for c in (cfg1, cfg2, cfg3)}) == 3
    with pytest.raises(StudioError) as error:
        guard_request(cfg3, 'paper_publish_to_drive', {'expected_config_revision': cfg1['_config_revision']})
    assert error.value.code == 'CONFIG_CHANGED'
    assert history.read_bytes() == b'historical bytes'


def test_same_operation_is_idempotent_and_stale_transition_is_refused(prepared):
    _, _, config = prepared
    project.change_binding(config, 'bound', operation_id='bind-once', authorized=True)
    revision = sha(config.read_bytes())
    result = project.change_binding(config, 'bound', operation_id='bind-once', authorized=True)
    assert result['status'] == 'already_applied'
    assert sha(config.read_bytes()) == revision
    with pytest.raises(StudioError) as error:
        project.change_binding(config, 'unbound', operation_id='old-tab', authorized=True,
                               expected_revision='0' * 64)
    assert error.value.code == 'CONFIG_CHANGED'


def test_failed_readback_restores_config(prepared, monkeypatch):
    _, _, config = prepared
    before = config.read_bytes()
    real = project.load_config
    count = 0

    def fail_readback(path):
        nonlocal count
        count += 1
        if count == 3:
            raise RuntimeError('injected readback failure')
        return real(path)

    monkeypatch.setattr(project, 'load_config', fail_readback)
    with pytest.raises(RuntimeError, match='injected'):
        project.change_binding(config, 'bound', operation_id='broken-readback', authorized=True)
    assert config.read_bytes() == before


def test_busy_work_blocks_unbind(prepared, monkeypatch):
    _, _, config = prepared
    project.change_binding(config, 'bound', operation_id='bind', authorized=True)
    before = config.read_bytes()

    def busy(_):
        raise StudioError('BINDING_BUSY', 'fixture job is running')

    monkeypatch.setattr(project, '_idle', busy)
    with pytest.raises(StudioError) as error:
        project.change_binding(config, 'unbound', operation_id='unbind', authorized=True)
    assert error.value.code == 'BINDING_BUSY'
    assert config.read_bytes() == before


def test_status_has_precise_progress_without_claiming_chat_or_cloud(prepared):
    root, _, config = prepared
    result = project.status(paper_root=str(root / 'PaperWriting'))
    assert result['connection']['config_path'] == str(config)
    assert not result['connection']['drive']['cloud_verified']
    assert not result['connection']['chat_verified']
    assert result['review_delivery']['heading'] == 'Google Drive 在线审阅'
    assert result['next_action']['code'] == 'CONFIGURE_NATIVE_RUNTIME'


def test_legacy_connection_remains_compatible_and_invalid_state_is_closed():
    cfg = {'project_id': 'legacy', '_config_revision': 'a' * 64}
    guard_request(cfg, 'paper_edit_files', {})
    assert describe_binding(cfg)['state'] == 'legacy_fixed'
    cfg['binding_lifecycle'] = {'state': 'bound'}
    with pytest.raises(StudioError) as error:
        guard_request(cfg, 'paper_edit_files', {})
    assert error.value.code == 'BINDING_STATE_INVALID'


from test_rebind_transaction import setup as transaction_setup, Host


def test_managed_cross_project_switch_and_return_cannot_reactivate_old_revision(transaction_setup):
    from paper_studio.binding import transaction as tx
    profile, profile_path, cfgs = transaction_setup
    config = Path(profile['config_path'])
    project.change_binding(config, 'bound', operation_id='activate-lifecycle', authorized=True)
    original = load_config(config)
    first = project.switch_project(str(profile_path), 'beta', operation_id='to-beta',
                                   authorized=True, host=Host(profile))
    assert first['status'] == 'applied'
    beta = load_config(config)
    assert beta['project_id'] == 'beta'
    assert beta['binding_lifecycle']['generation'] != original['binding_lifecycle']['generation']
    with pytest.raises(StudioError) as error:
        guard_request(beta, 'paper_edit_files', {'expected_config_revision': original['_config_revision']})
    assert error.value.code == 'CONFIG_CHANGED'
    project.switch_project(str(profile_path), 'alpha', operation_id='back-alpha',
                           authorized=True, host=Host(profile))
    returned = load_config(config)
    assert returned['project_id'] == 'alpha'
    assert returned['_config_revision'] != original['_config_revision']
    with pytest.raises(StudioError) as error:
        guard_request(returned, 'paper_pdf_preview', {'expected_config_revision': original['_config_revision']})
    assert error.value.code == 'CONFIG_CHANGED'


def test_failed_binding_transition_can_retry_same_operation(prepared, monkeypatch):
    _, _, config = prepared
    original = project.load_config
    count = 0

    def broken_once(path):
        nonlocal count
        count += 1
        if count == 3:
            raise RuntimeError('injected readback failure')
        return original(path)

    monkeypatch.setattr(project, 'load_config', broken_once)
    with pytest.raises(RuntimeError):
        project.change_binding(config, 'bound', operation_id='retry-once', authorized=True)
    monkeypatch.setattr(project, 'load_config', original)
    reply = project.change_binding(config, 'bound', operation_id='retry-once', authorized=True)
    assert reply['status'] == 'bound'
    record = json.loads(Path(reply['record']).read_bytes())
    assert record['status'] == 'applied'


def test_gateway_forwards_verified_revision_to_native_provider(prepared, monkeypatch):
    from paper_studio.gateway.main import Gateway
    from paper_studio.provider import main as provider
    _, _, config = prepared
    project.change_binding(config, 'bound', operation_id='gateway-bind', authorized=True)
    cfg = load_config(config)
    forwarded = []
    monkeypatch.setattr(provider.jobs, 'submit',
                        lambda selected, kind, request: {'build_id': 'rb_' + '1' * 24, 'status': 'queued'})

    class Native:
        def call(self, name, request):
            assert name == 'plugin_tool'
            if request['action'] == 'describe':
                return {'structuredContent': {'binding': 'wc_pbind_synthetic'}}
            forwarded.append(request['arguments'])
            value = provider.dispatch(load_config(config), 'paper_tex_build_submit', request['arguments'])
            return {'structuredContent': value}

    gateway = Gateway(str(config))
    monkeypatch.setattr(gateway, 'client', lambda *args, **kwargs: Native())
    args = {'project_id': cfg['project_id'], 'request_id': 'gateway-request',
            'tex_path': 'manuscript/main.tex', 'expected_revision': 'a' * 64,
            'expected_config_revision': cfg['_config_revision']}
    result = gateway.call('paper_tex_build_submit', args)
    assert result['build_id'] == 'rb_' + '1' * 24
    assert forwarded[0]['expected_config_revision'] == cfg['_config_revision']


def test_new_setup_admits_writing_and_current_build_preview(prepared):
    from paper_studio.capabilities import admitted_tool_names
    from paper_studio.gateway.preview import enabled
    _, _, config = prepared
    cfg = load_config(config)
    tools = admitted_tool_names(cfg)
    assert cfg['admission_profile'] == 'paper-editor.project.v1'
    assert {'paper_edit_files', 'paper_tex_build_submit', 'paper_pdf_preview',
            'paper_build_artifact', 'paper_project_context'} <= tools
    assert enabled(cfg)


def test_legacy_custom_mapping_preserves_scopes_and_historical_builds(tmp_path, monkeypatch):
    monkeypatch.setattr(project, 'toolchain_status', lambda *args: {'verification': 'fixture'})
    root = tmp_path / 'research'
    paper = root / 'PaperWrite'
    (paper / 'v0.01').mkdir(parents=True)
    baseline = paper / 'v0.01/main.tex'
    baseline.write_text('Original author manuscript')
    contract = {'project_id': 'legacy-paper', 'workspace_version': 'v0.01',
                'paths': {'manuscript': 'v0.01', 'figures': 'v0.01/figures',
                          'references': 'v0.01/references', 'reviews': 'v0.01/reviews',
                          'builds': 'v0.01/builds'}}
    (paper / 'PROJECT.yaml').write_text(json.dumps(contract))
    result = project.setup(project_root=str(root), project_id='legacy-paper',
                           state_root=str(tmp_path / 'private'))
    cfg = load_config(result['connection']['config_path'])
    assert cfg['manuscript_roots'] == ['v0.01']
    assert set(cfg['writable_roots']) == {'v0.01', 'v0.01/figures',
                                         'v0.01/references', 'v0.01/reviews'}
    assert 'v0.01/builds' in cfg['readonly_roots']
    assert cfg['artifact_root'] == str(paper / 'builds')
    assert result['build_locations']['declared_historical_builds'] == str(paper / 'v0.01/builds')
    assert result['build_locations']['runtime_output_root'] == str(paper / 'builds')
    assert baseline.read_text() == 'Original author manuscript'
    assert not (root / 'PaperWriting').exists()
    assert not (paper / 'manuscript').exists()


def test_windows_default_preflights_wsl_without_creating_path_bound_metadata(tmp_path, monkeypatch):
    root = tmp_path / "Research with spaces"
    root.mkdir()
    private = tmp_path / 'private'
    monkeypatch.setattr(project, '_windows_host', lambda: True)
    monkeypatch.setattr(project, '_wsl_inventory', lambda: ('wsl.exe', ['Selected-Linux']))
    monkeypatch.setattr(project, '_wsl_path',
                        lambda exe, distribution, path: '/mapped/' + Path(path).name)
    result = project.setup(project_root=str(root), project_id='portable-paper',
                           state_root=str(private), connection_name="Author's paper",
                           gateway_executable='/isolated/venv/bin/paper-project')
    assert result['metadata_written'] is False
    assert not (root / 'PaperWriting').exists()
    assert not private.exists()
    action = result['next_action']
    assert action['code'] == 'RUN_SETUP_ON_GATEWAY_HOST'
    assert action['command'][:4] == ['wsl.exe', '--distribution', 'Selected-Linux', '--exec']
    assert '/mapped/Research with spaces' in action['command']
    assert "Author''s paper" in action['command_powershell']
    assert action['command'][4] == '/isolated/venv/bin/paper-project'


def test_windows_preflight_requires_an_explicit_choice_between_distributions(tmp_path, monkeypatch):
    root = tmp_path / 'research'
    root.mkdir()
    monkeypatch.setattr(project, '_windows_host', lambda: True)
    monkeypatch.setattr(project, '_wsl_inventory', lambda: ('wsl.exe', ['First-Linux', 'Second-Linux']))
    result = project.setup(project_root=str(root), project_id='portable-paper')
    assert result['next_action']['code'] == 'SELECT_WSL_DISTRIBUTION'
    assert result['next_action']['choices'] == ['First-Linux', 'Second-Linux']
    assert not (root / 'PaperWriting').exists()


def test_windows_without_wsl_retains_a_non_mutating_host_selection_step(tmp_path, monkeypatch):
    root = tmp_path / 'research'
    root.mkdir()
    monkeypatch.setattr(project, '_windows_host', lambda: True)
    monkeypatch.setattr(project, '_wsl_inventory', lambda: (None, []))
    result = project.setup(project_root=str(root), project_id='portable-paper')
    assert result['review_delivery']['primary'] == 'google_drive_preview'
    assert result['next_action']['code'] == 'SELECT_POSIX_GATEWAY_HOST'
    assert result['next_action']['command'] == ['wsl.exe', '--install']
    assert not (root / 'PaperWriting').exists()


def test_windows_existing_material_workspace_is_not_reinitialized_on_wsl(tmp_path, monkeypatch):
    root = tmp_path / 'research'
    paper = root / 'PaperWriting'
    paper.mkdir(parents=True)
    marker = paper / 'PROJECT.yaml'
    marker.write_text('Windows author metadata')
    monkeypatch.setattr(project, '_windows_host', lambda: True)
    monkeypatch.setattr(project, '_wsl_inventory', lambda: ('wsl.exe', ['Selected-Linux']))
    monkeypatch.setattr(project, '_wsl_path',
                        lambda exe, distribution, path: '/mapped/' + Path(path).name)
    result = project.setup(project_root=str(root), project_id='portable-paper',
                           gateway_executable='/isolated/venv/bin/paper-project')
    assert result['next_action']['code'] == 'EXISTING_WORKSPACE_HOST_REVIEW'
    assert '--exec' not in result['next_action']['command']
    assert marker.read_text() == 'Windows author metadata'
    assert not (paper / project.SETUP_FILE).exists()


def test_windows_explicit_material_mode_keeps_native_material_preparation(tmp_path, monkeypatch):
    root = tmp_path / 'research'
    root.mkdir()
    monkeypatch.setattr(project, '_windows_host', lambda: True)
    monkeypatch.setattr(project, '_wsl_inventory', lambda: (None, []))
    monkeypatch.setattr(project, 'toolchain_status', lambda *args: {'verification': 'fixture'})
    result = project.setup(project_root=str(root), project_id='native-materials',
                           state_root=str(tmp_path / 'private'), gateway_host='local-materials')
    assert result['status'] == 'local_setup_prepared'
    assert result['gateway_command'] is None
    assert result['controlled_gateway_supported_on_current_host'] is False
    assert (root / 'PaperWriting/PROJECT.yaml').is_file()
