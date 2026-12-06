"""Offline complete transitions and injected failures; no production services."""
from copy import deepcopy
import fcntl
import json
import os
from pathlib import Path
import tomllib

import pytest
import yaml

from management import paper_deploy as dep
from paper_studio.binding.toml import dump_toml
from paper_studio.binding.configuration import capture, dump_manifest, load_manifest
from paper_studio.binding import transaction as tx
from paper_studio.security.policy import StudioError, encoded, sha


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cfgs = []
    for name in ('alpha', 'beta'):
        base = tmp_path / name
        root, state = base / 'PaperWriting', base / 'state'
        for relative in ('manuscript', 'references', 'figures', 'reviews', 'materials', 'builds', 'manuscript/builds'):
            (root / relative).mkdir(parents=True, exist_ok=True)
        state.mkdir()
        (state / 'drive-publications').mkdir()
        (state / 'drive-publications/R10.json').write_text(json.dumps({'project_id': name}))
        (root / 'PROJECT.yaml').write_text(json.dumps({'project_id': name, 'paper_writing_root': str(root)}))
        (root / 'manuscript/main.tex').write_text('Hello ' + name)
        cfgs.append({'schema_version': 1, 'software_id': 'webcodex-paper-studio',
            'instance_id': 'selected', 'client_id': 'runner', 'project_id': name,
            'project_root': str(root), 'artifact_root': str(root / 'builds'),
            'artifact_layout': 'project-builds-v1', 'state_root': str(state),
            'native_project': 'agent:runner:' + name,
            'native_artifact_project': 'agent:runner:' + name + '-artifacts',
            'writable_roots': ['manuscript', 'references', 'figures', 'reviews'],
            'readonly_roots': ['PROJECT.yaml', 'builds', 'materials', 'manuscript/builds'],
            'manuscript_roots': ['manuscript'], 'admission_profile': 'paper-editor.v1',
            'allowed_edit_kinds': ['create', 'edit', 'rename', 'delete'],
            'extension_version': '0.7.2-fixture', 'provider_id': 'research-build',
            'server_url': 'http://localhost/fixture-only',
            'credentials': {'reader': '/not-read/reader', 'writer': '/not-read/writer', 'builder': '/not-read/builder'},
            'drive_oauth_file': '/not-read/shared-oauth', 'drive_folder_id': name + '_private_folder',
            'execution_policy': {'tex_targets': {'main': {
                'tex_path': 'manuscript/main.tex', 'working_directory': 'manuscript',
                'tex_search_paths': ['references'], 'build_profile': 'xelatex',
                'bibliography_engine': 'bibtex', 'use_latexmk': False}},
                'figure_root': 'figures', 'figure_map': 'figures/map.json',
                'expected_figures': 0, 'expected_tables': 0, 'render_tex_previews': False}})
    catalog = tmp_path / 'catalog'
    catalog.mkdir()
    for cfg in cfgs:
        (catalog / (cfg['project_id'] + '.json')).write_bytes(dump_manifest(capture(cfg)))
    config = tmp_path / 'connection.json'
    config.write_bytes(encoded(cfgs[0]))
    runtime = tmp_path / 'runtime'
    registry = runtime / 'project-registry'
    registry.mkdir(parents=True)
    for name, path, editable in [('alpha', cfgs[0]['project_root'], True), ('alpha-artifacts', cfgs[0]['artifact_root'], False)]:
        (registry / (name + '.toml')).write_bytes(dump_toml({'id': name, 'path': path, 'allow_patch': editable}))
    runner = runtime / 'runner.toml'
    runner.write_bytes(dump_toml({'client_id': 'runner',
        'policy': {'allowed_roots': [cfgs[0]['project_root']], 'allow_raw_shell': False, 'allow_cwd_anywhere': False},
        'plugins': {'providers': [{'id': 'research-build', 'command': '/trusted/python',
            'args': ['/trusted/provider.py', '--config', str(config)], 'cwd': '/trusted'}]}}))
    tunnel = tmp_path / 'selected.yaml'
    tunnel.write_text(yaml.safe_dump({'control_plane': {'tunnel_id': 'tunnel_' + '1' * 32, 'api_key': 'fixture-not-a-secret'},
                                    'mcp': {'commands': [{'command': '/trusted/fixed-gateway --config ' + str(config)}]}}))
    drop = tmp_path / 'dropin'
    drop.mkdir()
    p = {'schema': tx.PROFILE, 'instance_id': 'selected', 'client_id': 'runner',
        'config_path': str(config), 'runner_config': str(runner), 'runner_service': 'fixture-runner.service',
        'tunnel': {'alias': 'selected', 'tunnel_id': 'tunnel_' + '1' * 32, 'profile_path': str(tunnel)},
        'dropin_path': str(drop / 'binding.conf'), 'backup_root': str(tmp_path / 'backups'),
        'project_catalog': str(catalog), 'readiness': {'attempts': 1, 'interval_seconds': 0},
        'legacy_job_roots': [], 'fixture_only': True}
    profile = tmp_path / 'profile.json'
    profile.write_bytes(encoded(p))
    # The transaction tests target exact configuration transitions. Dependency
    # resolution and pinned helpers have separate real local preflight tests.
    monkeypatch.setattr(tx, 'preflight', lambda cfg, manifest: {
        'status': 'fixture-local-preflight', 'project_id': cfg['project_id'],
        'contract_sha256': manifest['contract_sha256'], 'services_probed': False,
        'build_targets': []})
    return tx.load_profile(profile), profile, cfgs


def test_profile_path_not_replaced_by_peer_config(setup):
    _, profile, _ = setup
    value = json.loads(profile.read_text())
    peer = profile.parent / 'peer.json'
    peer.write_text('{}')
    value['peer_config_paths'] = [str(peer)]
    profile.write_bytes(encoded(value))
    loaded = tx.load_profile(profile)
    assert loaded['_path'] == str(profile)
    assert loaded['_sha256'] == sha(profile.read_bytes())


def reviewed(setup, project='beta', operation='switch-beta'):
    p, profile, _ = setup
    plan, changes, old, new, manifest = tx.compute(p, project, operation)
    path = Path(p['_path']).parent / (operation + '.plan.json')
    path.write_bytes(encoded(plan))
    return path, plan, changes, old, new, manifest


class Host:
    def __init__(self, p):
        self.p = p
        self.events = []
        self.live = True
        self.runner = True
        self.busy = False
        self.duplicate = False
        self.fail_start = set()
        self.on_stop = None
        self.on_readback = None

    def cfg(self):
        return json.loads(Path(self.p['config_path']).read_text())

    def singleton(self):
        if self.duplicate:
            raise ValueError('duplicate stdio')

    def idle(self, old, new):
        self.events.append('idle')
        if self.busy:
            raise ValueError('busy')

    def verify_target(self, cfg, manifest):
        self.events.append('verify-' + cfg['project_id'])
        return {'project_id': cfg['project_id'], 'read_only': True}

    def tunnel_status(self, alias):
        return {'process_running': self.live, 'healthz': 200, 'readyz': 200, 'tunnel_id': self.p['tunnel']['tunnel_id']}

    def tunnel(self, *args, **kwargs):
        self.events.append('tunnel-' + args[0])
        if args[0] == 'stop':
            self.live = False
            if self.on_stop:
                self.on_stop(self)
        elif args[0] == 'connect':
            assert not self.live, 'Second stdio client'
            self.live = True

    def systemctl(self, *args):
        self.events.append('service-' + args[0])
        if args[0] == 'stop':
            self.runner = False
        elif args[0] == 'start':
            if self.cfg()['project_id'] in self.fail_start:
                raise ValueError('start rejected ' + self.cfg()['project_id'])
            self.runner = True

    def service_stopped(self):
        return not self.runner

    def runtime_status(self, path):
        return {'native': {'focus': {'status': 'online' if self.runner else 'offline', 'client_id': 'runner', 'active_jobs': 0}},
                'provider': {'status': 'ready'}, 'extension_version': self.cfg()['extension_version']}

    def readback(self, cfg, contract_sha256, required):
        assert self.cfg()['project_id'] == cfg['project_id']
        assert sha((Path(cfg['project_root']) / 'PROJECT.yaml').read_bytes()) == contract_sha256
        assert (Path(cfg['state_root']) / 'routing-unavailable.json').is_file()
        if self.on_readback:
            self.on_readback(self, cfg)
        return {'project_id': cfg['project_id'], 'native_contract_read_verified': True,
                'required_capabilities_verified': required}

    def sleep(self, seconds):
        pass


def record(p, operation='switch-beta'):
    return json.loads((Path(p['backup_root']) / operation / 'binding.json').read_text())


def assert_original(changes):
    for path, (before, _, _) in changes.items():
        assert tx.read(path, True) == before


def assert_markers(cfgs, exists):
    for cfg in cfgs:
        assert (Path(cfg['state_root']) / 'routing-unavailable.json').exists() is exists


def test_plan_readonly_shared_auth_exact_target_and_project_state_isolation(setup):
    p, _, cfgs = setup
    before = {x: x.read_bytes() for x in Path(p['_path']).parent.rglob('*') if x.is_file()}
    _, plan, changes, old, new, _ = reviewed(setup)
    for path, raw in before.items():
        assert path.read_bytes() == raw
    assert not Path(p['backup_root']).exists()
    assert old['state_root'] != new['state_root']
    assert new['drive_folder_id'] == cfgs[1]['drive_folder_id']
    assert new['execution_policy'] == cfgs[1]['execution_policy']
    for key in ('admission_profile', 'credentials', 'drive_oauth_file', 'allowed_edit_kinds'):
        assert new[key] == old[key]
    assert Path(p['tunnel']['profile_path']) not in changes
    assert plan['shared_auth_preserved'] and not plan['runtime_release_changed']
    for cfg in cfgs:
        assert json.loads((Path(cfg['state_root']) / 'drive-publications/R10.json').read_text())['project_id'] == cfg['project_id']


def test_apply_then_explicit_rollback_restores_all_exact_bytes_and_registry(setup):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    host = Host(p)
    result = tx.apply(profile, plan_path, authorized=True, host=host)
    assert result['status'] == 'applied' and host.cfg()['project_id'] == 'beta'
    assert host.events.index('tunnel-stop') < host.events.index('service-stop')
    assert host.events.count('tunnel-connect') == 1
    registry = Path(p['runner_config']).parent / 'project-registry'
    assert tomllib.loads((registry / 'alpha.toml').read_text())['allow_patch'] is False
    assert tomllib.loads((registry / 'beta.toml').read_text())['allow_patch'] is True
    assert_markers(cfgs, False)
    tx.rollback(result['record'], authorized=True, host=host)
    assert_original(changes)
    assert host.cfg()['project_id'] == 'alpha' and host.live and host.runner
    assert host.events.count('tunnel-connect') == 2
    assert_markers(cfgs, False)


@pytest.mark.parametrize('legacy_record',[False,True],ids=['current-record','older-record'])
def test_indexed_rollback_preserves_flag_and_never_scans_retained_jobs(setup,monkeypatch,legacy_record):
    from paper_studio.provider import job_index
    p,profile,cfgs=setup
    for cfg in cfgs:
        cfg['job_index']={'enabled':True}
        job_index.import_history(cfg,authorized=True)
        (Path(p['project_catalog'])/(cfg['project_id']+'.json')).write_bytes(dump_manifest(capture(cfg)))
    Path(p['config_path']).write_bytes(encoded(cfgs[0]))
    plan_path,plan,*_=reviewed(setup,operation='indexed-roundtrip')
    assert all(row['job_index']=={'enabled':True} for row in plan['project_boundaries'])
    host=Host(p)
    result=tx.apply(profile,plan_path,authorized=True,host=host)
    if legacy_record:
        record=json.loads(Path(result['record']).read_bytes())
        for boundary in record['plan']['project_boundaries']:
            boundary.pop('job_index')
        Path(result['record']).write_bytes(encoded(record))
    forbidden=[Path(cfg['artifact_root']) for cfg in cfgs]
    forbidden.extend(Path(cfg['state_root'])/'drive-source-sync' for cfg in cfgs)
    original=Path.glob
    def no_history(path,pattern):
        if any(path==root or path.is_relative_to(root) for root in forbidden):
            pytest.fail('Actual rollback enumerated retained project jobs or synchronization history')
        return original(path,pattern)
    monkeypatch.setattr(Path,'glob',no_history)
    tx.rollback(result['record'],authorized=True,host=host)
    assert host.cfg()['project_id']=='alpha'
    assert_markers(cfgs,False)


def test_repeatable_round_trip_refreshes_outgoing_latest_targets_and_drive(setup):
    p, profile, cfgs = setup
    host = Host(p)
    plan_path, *_ = reviewed(setup)
    tx.apply(profile, plan_path, authorized=True, host=host)
    current = host.cfg()
    current['drive_folder_id'] = 'beta_new_publisher_folder'
    current['execution_policy']['tex_targets']['method_zh_r05'] = {
        'tex_path': 'manuscript/method.tex', 'working_directory': 'manuscript',
        'tex_search_paths': ['references'], 'build_profile': 'xelatex',
        'bibliography_engine': 'bibtex', 'use_latexmk': False}
    Path(p['config_path']).write_bytes(encoded(current))
    (Path(current['project_root']) / 'manuscript/method.tex').write_text('new target')
    return_plan, *_ = reviewed(setup, 'alpha', 'return-alpha')
    tx.apply(profile, return_plan, authorized=True, host=host)
    saved_beta = load_manifest(Path(p['project_catalog']) / 'beta.json')
    assert saved_beta['project']['drive_folder_id'] == 'beta_new_publisher_folder'
    assert 'method_zh_r05' in saved_beta['required_build_targets']
    again_plan, *_ = reviewed(setup, 'beta', 'beta-again')
    tx.apply(profile, again_plan, authorized=True, host=host)
    assert host.cfg()['drive_folder_id'] == 'beta_new_publisher_folder'
    assert 'method_zh_r05' in host.cfg()['execution_policy']['tex_targets']
    assert host.cfg()['state_root'] == cfgs[1]['state_root']
    for cfg in cfgs:
        assert json.loads((Path(cfg['state_root']) / 'drive-publications/R10.json').read_text())['project_id'] == cfg['project_id']
    assert_markers(cfgs, False)


def test_round_trip_accepts_legacy_native_aliases_without_restoring_old_writes(setup):
    p, profile, _ = setup
    registry = Path(p['runner_config']).parent / 'project-registry'
    for original, legacy in [('alpha', 'legacy-main'), ('alpha-artifacts', 'legacy-artifacts')]:
        path = registry / (original + '.toml')
        value = tomllib.loads(path.read_text())
        value['id'] = legacy
        path.rename(registry / (legacy + '.toml'))
        (registry / (legacy + '.toml')).write_bytes(dump_toml(value))
    current = json.loads(Path(p['config_path']).read_text())
    current['native_project'] = 'agent:runner:legacy-main'
    current['native_artifact_project'] = 'agent:runner:legacy-artifacts'
    Path(p['config_path']).write_bytes(encoded(current))
    host = Host(p)
    plan_path, *_ = reviewed(setup)
    tx.apply(profile, plan_path, authorized=True, host=host)
    return_plan, *_ = reviewed(setup, 'alpha', 'return-alpha')
    tx.apply(profile, return_plan, authorized=True, host=host)
    assert host.cfg()['project_id'] == 'alpha'
    assert tomllib.loads((registry / 'legacy-main.toml').read_text())['allow_patch'] is False
    assert tomllib.loads((registry / 'alpha.toml').read_text())['allow_patch'] is True


def test_partial_write_failure_automatically_restores_all_files(setup, monkeypatch):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    original = dep._write
    calls = []
    def fail_once(path, raw, mode):
        calls.append(str(path))
        if len(calls) == 2:
            raise OSError('injected second write failure')
        return original(path, raw, mode)
    monkeypatch.setattr(dep, '_write', fail_once)
    host = Host(p)
    with pytest.raises(OSError, match='second write'):
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert record(p)['status'] == 'rolled_back'
    assert_original(changes)
    assert host.cfg()['project_id'] == 'alpha' and host.live and host.runner
    assert_markers(cfgs, False)


def test_target_start_failure_restores_source_and_preserves_error_record(setup):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    host = Host(p)
    host.fail_start = {'beta'}
    with pytest.raises(ValueError, match='start rejected beta'):
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert record(p)['status'] == 'rolled_back'
    assert_original(changes)
    assert host.cfg()['project_id'] == 'alpha' and host.live and host.runner
    assert_markers(cfgs, False)


def test_failed_restore_retains_two_markers_and_recover_restores_partial_state(setup):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    host = Host(p)
    host.fail_start = {'alpha', 'beta'}
    with pytest.raises(ValueError):
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert record(p)['status'] == 'rollback_failed'
    assert_markers(cfgs, True)
    host.fail_start.clear()
    rp = Path(p['backup_root']) / 'switch-beta/binding.json'
    assert tx.rollback(rp, authorized=True, host=host, recover=True)['status'] == 'rolled_back'
    assert_original(changes)
    assert host.live and host.runner
    assert_markers(cfgs, False)


@pytest.mark.parametrize('failure', ['busy', 'duplicate'])
def test_busy_or_second_stdio_has_no_stop_or_file_change(setup, failure):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    host = Host(p)
    setattr(host, failure, True)
    with pytest.raises(ValueError):
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert not any(event.startswith(('tunnel-', 'service-')) for event in host.events)
    assert_original(changes)
    assert not Path(p['backup_root']).exists()
    assert_markers(cfgs, False)


@pytest.mark.parametrize('which', ['config', 'manifest', 'contract', 'tunnel'])
def test_stale_plan_or_guard_is_rejected_before_stop(setup, which):
    p, profile, cfgs = setup
    plan_path, *_ = reviewed(setup)
    path = {'config': Path(p['config_path']), 'manifest': Path(p['project_catalog']) / 'beta.json',
            'contract': Path(cfgs[1]['project_root']) / 'PROJECT.yaml',
            'tunnel': Path(p['tunnel']['profile_path'])}[which]
    path.write_bytes(path.read_bytes() + b'\n')
    host = Host(p)
    with pytest.raises(StudioError):
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert not any(event.startswith(('tunnel-', 'service-')) for event in host.events)
    assert not Path(p['backup_root']).exists()
    assert_markers(cfgs, False)


def test_concurrent_third_party_output_is_not_overwritten_by_automatic_restore(setup):
    p, profile, cfgs = setup
    plan_path, *_ = reviewed(setup)
    host = Host(p)
    changed = Path(p['runner_config'])
    def third_party(host, cfg):
        if cfg['project_id'] == 'beta':
            changed.write_bytes(changed.read_bytes() + b'\n# third-party change\n')
    host.on_readback = third_party
    with pytest.raises(StudioError):
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert b'# third-party change' in changed.read_bytes()
    assert record(p)['status'] == 'rollback_failed'
    assert record(p)['recovery_error_code'] == 'ROLLBACK_CONCURRENT_CHANGE'
    assert_markers(cfgs, True)


def test_guard_changed_after_stop_never_reconnects_unreviewed_command(setup):
    p, profile, cfgs = setup
    plan_path, *_ = reviewed(setup)
    host = Host(p)
    tunnel = Path(p['tunnel']['profile_path'])
    def mutate_once(h):
        h.on_stop = None
        value = yaml.safe_load(tunnel.read_text())
        value['mcp']['commands'][0]['command'] = '/third-party/unreviewed-command'
        tunnel.write_text(yaml.safe_dump(value))
    host.on_stop = mutate_once
    with pytest.raises(StudioError):
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert 'tunnel-connect' not in host.events
    assert record(p)['status'] == 'rollback_failed'
    assert_markers(cfgs, True)


def test_explicit_rollback_refuses_concurrent_changes_without_overwriting(setup):
    p, profile, cfgs = setup
    plan_path, *_ = reviewed(setup)
    host = Host(p)
    result = tx.apply(profile, plan_path, authorized=True, host=host)
    target = Path(p['dropin_path'])
    target.write_bytes(target.read_bytes() + b'\n# concurrent edit\n')
    with pytest.raises(StudioError) as error:
        tx.rollback(result['record'], authorized=True, host=host)
    assert error.value.code == 'ROLLBACK_CONCURRENT_CHANGE'
    assert target.read_bytes().endswith(b'# concurrent edit\n')
    assert_markers(cfgs, True)


def test_outgoing_refresh_rejects_stale_required_capability_before_leaving(setup):
    p, profile, _ = setup
    plan_path, *_ = reviewed(setup)
    current = json.loads(Path(p['config_path']).read_text())
    current.pop('drive_folder_id')
    Path(p['config_path']).write_bytes(encoded(current))
    outgoing = Path(p['project_catalog']) / 'alpha.json'
    before = {path:path.read_bytes() for path in (Path(p['config_path']),outgoing,Path(p['runner_config']))}
    host = Host(p)
    with pytest.raises(StudioError) as caught:
        tx.apply(profile,plan_path,authorized=True,host=host)
    assert caught.value.code == 'SOURCE_PROFILE_STALE'
    assert caught.value.details['project_id'] == 'alpha'
    assert caught.value.details['missing_capabilities'] == [
        {'name':'paper_publish_to_drive','status':'not_configured','reason':'project_drive_publisher_not_configured'}]
    assert caught.value.details['missing_build_targets'] == []
    assert host.events == []
    assert all(path.read_bytes()==raw for path,raw in before.items())
    assert 'paper_publish_to_drive' in json.loads(outgoing.read_bytes())['required_capabilities']


@pytest.mark.parametrize('stale_kind',['legacy_release','build_target'])
def test_departure_static_requirements_report_exact_source_gap_without_writes(setup,monkeypatch,stale_kind):
    p,profile,cfgs=setup
    current=json.loads(Path(p['config_path']).read_bytes())
    if stale_kind=='legacy_release':
        current['admission_profile']='paper-editor.v4'
        current['target_index']={'enabled':True,'ingest_roots':['figures'],'seed_members':{}}
    else:
        current['execution_policy']['tex_targets']['alternate']=current['execution_policy']['tex_targets'].pop('main')
    Path(p['config_path']).write_bytes(encoded(current))
    tracked=[Path(p[key]) for key in ('config_path','runner_config')]
    tracked.extend(Path(p['project_catalog'])/(name+'.json') for name in ('alpha','beta'))
    before={path:path.read_bytes() for path in tracked}
    roots=[Path(cfg['artifact_root']) for cfg in cfgs]
    original=Path.glob
    def no_history(path,pattern):
        if any(path==root or path.is_relative_to(root) for root in roots):
            pytest.fail('Departure profile validation enumerated build history')
        return original(path,pattern)
    monkeypatch.setattr(Path,'glob',no_history)
    with pytest.raises(StudioError) as caught:
        tx.compute(p,'beta','stale-source-profile')
    assert caught.value.code=='SOURCE_PROFILE_STALE' and caught.value.details['project_id']=='alpha'
    if stale_kind=='legacy_release':
        missing={row['name']:row for row in caught.value.details['missing_capabilities']}
        assert missing['paper_version_save']['status']=='permission_denied'
        assert missing['paper_version_save']['reason']=='formal_release_requires_explicit_local_publication'
    else:
        assert caught.value.details['missing_build_targets']==['main']
    assert all(path.read_bytes()==raw for path,raw in before.items())
    assert_markers(cfgs,False)


def test_departure_preserves_valid_existing_requirements_and_new_targets(setup):
    p,_,_=setup
    source=Path(p['project_catalog'])/'alpha.json'
    previous=load_manifest(source)
    previous['required_capabilities']=['paper_project_context','paper_publish_to_drive']
    previous['required_build_targets']=['main']
    source.write_bytes(dump_manifest(previous))
    current=json.loads(Path(p['config_path']).read_bytes())
    current['execution_policy']['tex_targets']['method']=deepcopy(current['execution_policy']['tex_targets']['main'])
    current['execution_policy']['tex_targets']['method']['tex_path']='manuscript/method.tex'
    (Path(current['project_root'])/'manuscript/method.tex').write_text('New method entry')
    Path(p['config_path']).write_bytes(encoded(current))
    _,_,changes,*_=reviewed(setup)
    refreshed=json.loads(changes[source][1])
    assert set(previous['required_capabilities'])<=set(refreshed['required_capabilities'])
    assert refreshed['required_build_targets']==['main','method']


def test_new_registry_entry_after_review_is_rejected_without_stopping(setup):
    p, profile, cfgs = setup
    plan_path, *_ = reviewed(setup)
    registry = Path(p['runner_config']).parent / 'project-registry'
    (registry / 'late.toml').write_bytes(dump_toml({'id': 'late', 'path': str(Path(p['_path']).parent / 'unrelated'), 'allow_patch': False}))
    host = Host(p)
    with pytest.raises(StudioError):
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert not any(event.startswith(('tunnel-', 'service-')) for event in host.events)
    assert_markers(cfgs, False)


def test_busy_routing_lock_refuses_mutation_and_leaves_existing_markers_alone(setup):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    host = Host(p)
    fd = os.open(Path(cfgs[0]['state_root']) / 'routing.lock', os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            tx.apply(profile, plan_path, authorized=True, host=host)
    finally:
        os.close(fd)
    assert_original(changes)
    assert not any(event.startswith(('tunnel-', 'service-')) for event in host.events)
    assert_markers(cfgs, False)


def test_target_service_preflight_failure_has_no_mutation(setup):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    host = Host(p)
    def unavailable(*args):
        raise ValueError('OAuth unavailable before mutation')
    host.verify_target = unavailable
    with pytest.raises(ValueError, match='OAuth unavailable'):
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert_original(changes)
    assert not any(event.startswith(('tunnel-', 'service-')) for event in host.events)
    assert not Path(p['backup_root']).exists()
    assert_markers(cfgs, False)


def test_corrupt_backup_is_rejected_before_restoring_any_file(setup):
    p, profile, cfgs = setup
    plan_path, *_ = reviewed(setup)
    host = Host(p)
    result = tx.apply(profile, plan_path, authorized=True, host=host)
    r = record(p)
    backup = next(Path(row['backup']) for row in r['files'] if row['backup'])
    backup.write_bytes(b'corrupt original')
    after = {row['path']: tx.read(row['path'], True) for row in r['files']}
    stops = host.events.count('tunnel-stop')
    with pytest.raises(StudioError) as error:
        tx.rollback(result['record'], authorized=True, host=host)
    assert error.value.code == 'BACKUP_HASH_MISMATCH'
    assert all(tx.read(path, True) == raw for path, raw in after.items())
    assert host.events.count('tunnel-stop') == stops
    assert record(p)['status'] == 'applied'
    assert_markers(cfgs, False)


def test_recover_interrupted_partial_restore_accepts_only_owned_revisions(setup):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    host = Host(p)
    result = tx.apply(profile, plan_path, authorized=True, host=host)
    rp = Path(result['record'])
    r = record(p)
    # Model a crash during automatic restore: one file has its before bytes,
    # other files retain after bytes and both public routes remain closed.
    row = next(row for row in r['files'] if row['backup'])
    Path(row['path']).write_bytes(Path(row['backup']).read_bytes())
    r['status'] = 'switching'
    rp.write_bytes(encoded(r))
    for path in r['markers']:
        Path(path).write_bytes(encoded(r['marker_identity']))
    tx.rollback(rp, authorized=True, host=host, recover=True)
    assert_original(changes)
    assert_markers(cfgs, False)
    assert host.cfg()['project_id'] == 'alpha'


def test_authorization_and_fixture_host_required_without_service_effects(setup):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    host = Host(p)
    with pytest.raises(StudioError) as error:
        tx.apply(profile, plan_path, host=host)
    assert error.value.code == 'AUTHORIZATION_REQUIRED'
    with pytest.raises(StudioError) as error:
        tx.apply(profile, plan_path, authorized=True)
    assert error.value.code == 'FIXTURE_ONLY'
    assert host.events == []
    assert_original(changes)
    assert_markers(cfgs, False)


def test_unrelated_existing_routing_marker_is_not_claimed_or_removed(setup):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    marker = Path(cfgs[1]['state_root']) / 'routing-unavailable.json'
    marker.write_text('{"transaction":"someone-else"}')
    host = Host(p)
    with pytest.raises(StudioError) as error:
        tx.apply(profile, plan_path, authorized=True, host=host)
    assert error.value.code == 'BINDING_UNAVAILABLE'
    assert marker.read_text() == '{"transaction":"someone-else"}'
    assert not any(event.startswith(('tunnel-', 'service-')) for event in host.events)
    assert_original(changes)


def test_recover_completed_rollback_with_markers_left_by_baseexception(setup, monkeypatch):
    p, profile, cfgs = setup
    plan_path, _, changes, *_ = reviewed(setup)
    host = Host(p)
    result = tx.apply(profile, plan_path, authorized=True, host=host)
    def interrupted_marker_cleanup(*args):
        raise KeyboardInterrupt('crash after rolled_back receipt before marker removal')
    with monkeypatch.context() as patch:
        patch.setattr(tx, '_clear_markers', interrupted_marker_cleanup)
        with pytest.raises(KeyboardInterrupt):
            tx.rollback(result['record'], authorized=True, host=host)
    assert record(p)['status'] == 'rolled_back'
    assert_original(changes)
    assert_markers(cfgs, True)
    tx.rollback(result['record'], authorized=True, host=host, recover=True)
    assert record(p)['status'] == 'rolled_back'
    assert_original(changes)
    assert_markers(cfgs, False)


def test_recover_applied_live_native_busy_refused_before_markers_or_stop(setup):
    p, profile, cfgs = setup
    plan_path, *_ = reviewed(setup)
    host = Host(p)
    result = tx.apply(profile, plan_path, authorized=True, host=host)
    stops = host.events.count('tunnel-stop')
    host.busy = True
    with pytest.raises(ValueError, match='busy'):
        tx.rollback(result['record'], authorized=True, host=host, recover=True)
    assert record(p)['status'] == 'applied'
    assert host.cfg()['project_id'] == 'beta'
    assert host.events.count('tunnel-stop') == stops
    assert_markers(cfgs, False)


@pytest.mark.parametrize('which', [0, 1], ids=['source', 'target'])
@pytest.mark.parametrize('kind', ['source_sync', 'provider_build'])
def test_source_or_target_durable_background_work_blocks_restore(setup, which, kind):
    p, profile, cfgs = setup
    plan_path, *_ = reviewed(setup)
    host = Host(p)
    result = tx.apply(profile, plan_path, authorized=True, host=host)
    cfg = cfgs[which]
    if kind == 'source_sync':
        status = Path(cfg['state_root']) / 'drive-source-sync/requests/background.json'
        payload = {'project_id': cfg['project_id'], 'status': 'syncing', 'request_id': 'background'}
    else:
        status = Path(cfg['artifact_root']) / 'rb_background/status.json'
        payload = {'project_id': cfg['project_id'], 'status': 'running', 'build_id': 'rb_background'}
    status.parent.mkdir(parents=True, exist_ok=True)
    status.write_bytes(encoded(payload))
    before = {row['path']: tx.read(row['path'], True) for row in record(p)['files']}
    stops = host.events.count('tunnel-stop')
    with pytest.raises(StudioError) as error:
        tx.rollback(result['record'], authorized=True, host=host)
    assert error.value.code == 'ROLLBACK_BUSY'
    assert all(tx.read(path, True) == raw for path, raw in before.items())
    assert host.events.count('tunnel-stop') == stops
    assert_markers(cfgs, True)


def test_missing_readonly_mount_uses_optional_systemd_prefix(setup):
    p, _, cfgs = setup
    target = Path(p['project_catalog']) / 'beta.json'
    manifest = load_manifest(target)
    manifest['project']['readonly_roots'].append('materials/not-created.json')
    target.write_bytes(dump_manifest(manifest))
    _, _, changes, *_ = reviewed(setup)
    dropin = changes[Path(p['dropin_path'])][1].decode()
    missing = Path(cfgs[1]['project_root']) / 'materials/not-created.json'
    assert '-"' + str(missing) + '"' in dropin
    readonly_line = next(line for line in dropin.splitlines() if line.startswith('ReadOnlyPaths=') and len(line) > len('ReadOnlyPaths='))
    assert '"' + cfgs[1]['project_root'] + '"' in readonly_line


@pytest.mark.parametrize('provider_field', [True, False], ids=['explicit-provider', 'default-provider'])
def test_preserve_existing_runner_shell_policy_and_unrelated_providers(setup, provider_field):
    p, _, _ = setup
    runner_path = Path(p['runner_config'])
    runner = tomllib.loads(runner_path.read_text())
    runner['policy']['allow_raw_shell'] = True
    runner['policy']['allow_cwd_anywhere'] = True
    other = {'id': 'unrelated-local-tool', 'command': '/other/python', 'args': ['/other/provider.py'], 'cwd': '/other'}
    runner['plugins']['providers'].append(deepcopy(other))
    runner_path.write_bytes(dump_toml(runner))
    if not provider_field:
        config = json.loads(Path(p['config_path']).read_text())
        config.pop('provider_id')
        Path(p['config_path']).write_bytes(encoded(config))
    _, _, changes, *_ = reviewed(setup)
    switched_runner = tomllib.loads(changes[runner_path][1].decode())
    assert switched_runner['policy']['allow_raw_shell'] is True
    assert switched_runner['policy']['allow_cwd_anywhere'] is True
    assert switched_runner['plugins']['providers'] == runner['plugins']['providers']
    assert switched_runner['plugins']['providers'][1] == other


def test_duplicate_selected_provider_is_rejected_even_with_other_providers(setup):
    p, _, _ = setup
    runner_path = Path(p['runner_config'])
    runner = tomllib.loads(runner_path.read_text())
    runner['plugins']['providers'].append(deepcopy(runner['plugins']['providers'][0]))
    runner_path.write_bytes(dump_toml(runner))
    with pytest.raises(StudioError) as error:
        reviewed(setup)
    assert error.value.code == 'PROVIDER_CONFLICT'


def test_target_registry_filename_with_other_internal_id_uses_fallback_and_rolls_back(setup):
    p, profile, cfgs = setup
    registry = Path(p['runner_config']).parent / 'project-registry'
    legacy_path = registry / 'beta.toml'
    original = dump_toml({'id': 'legacy-beta-alias', 'path': cfgs[0]['project_root'], 'allow_patch': True})
    legacy_path.write_bytes(original)
    plan_path, _, changes, *_ = reviewed(setup)
    fallback = registry / 'paper-studio-binding-beta.toml'
    assert fallback in changes and changes[fallback][0] is None
    assert tomllib.loads(changes[fallback][1].decode()) == {
        'id': 'beta', 'path': cfgs[1]['project_root'], 'allow_patch': True}
    host = Host(p)
    result = tx.apply(profile, plan_path, authorized=True, host=host)
    assert tomllib.loads(legacy_path.read_text())['id'] == 'legacy-beta-alias'
    assert tomllib.loads(legacy_path.read_text())['allow_patch'] is False
    assert tomllib.loads(fallback.read_text())['id'] == 'beta'
    tx.rollback(result['record'], authorized=True, host=host)
    assert legacy_path.read_bytes() == original
    assert not fallback.exists()
    assert_original(changes)


@pytest.mark.parametrize('legacy_flag',[False,True])
def test_audited_closed_job_does_not_block_rollback_even_with_legacy_flag(setup,legacy_flag):
    from management import paper_build_recovery as recovery
    p,profile,cfgs=setup
    plan_path,_,changes,*_=reviewed(setup)
    host=Host(p);result=tx.apply(profile,plan_path,authorized=True,host=host)
    cfg=cfgs[0];bid='rb_'+'a'*24;job=Path(cfg['artifact_root'])/bid;job.mkdir()
    (job/'status.json').write_bytes(encoded({'project_id':cfg['project_id'],'build_id':bid,'kind':'figure',
        'status':'recovery_required','recovery_required':True,'artifacts':[]}))
    recovery.close(cfg,bid,'Dedicated fixture dead job closure checked before rollback',authorized=True,units=lambda:[])
    if legacy_flag:
        value=json.loads((job/'status.json').read_text());value['recovery_required']=True
        (job/'status.json').write_bytes(encoded(value))
    assert recovery.verified_operator_closure(cfg,bid)
    tx.rollback(result['record'],authorized=True,host=host)
    assert_original(changes);assert_markers(cfgs,False)


def test_readonly_target_registration_matches_actual_readback_contract(setup):
    p,profile,_=setup
    path=Path(p['project_catalog'])/'beta.json';manifest=load_manifest(path)
    manifest['project']['writable_roots']=[];manifest['project'].pop('manuscript_roots',None)
    manifest['required_capabilities']=[]
    path.write_bytes(dump_manifest(manifest))
    plan_path,_,changes,*_=reviewed(setup)
    registry=Path(p['runner_config']).parent/'project-registry'/'beta.toml'
    assert tomllib.loads(changes[registry][1].decode())['allow_patch'] is False
    tx.apply(profile,plan_path,authorized=True,host=Host(p))
    assert tomllib.loads(registry.read_text())['allow_patch'] is False
