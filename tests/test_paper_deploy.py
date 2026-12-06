"""Deployment tool: plan, conditional apply, readiness, automatic restore and rollback.

Everything runs against a temporary synthetic instance and a recording fake
host. No systemd unit, Tunnel, Native server or production file is touched.
"""
import json
import os
from pathlib import Path
import shutil
import stat

import pytest

from management import paper_deploy as deploy
from management.paper_release import build_release

ROOT = Path(__file__).resolve().parents[1]
SECRET = 'rk_fixture_secret_value_never_logged'


def test_delete_admission_ceiling_requires_exact_precondition():
    before = {'admitted_tools': ['paper_read_files'], 'project_id': 'fixture'}
    op = {'op': 'delete', 'pointer': '/admitted_tools', 'expect': ['paper_read_files']}
    assert deploy.apply_json_ops(before, [op]) == {'project_id': 'fixture'}
    assert before['admitted_tools'] == ['paper_read_files']
    for wrong in ({'project_id': 'fixture'}, {'admitted_tools': ['paper_edit_files']}):
        with pytest.raises(deploy.DeployError, match='Current value differs'):
            deploy.apply_json_ops(wrong, [op])



class FakeHost:
    def __init__(self, inst):
        self.inst = inst; self.calls = []; self.runner = True; self.tunnel_alive = True
        self.active = []; self.stuck_tunnel = False; self.connect_exit = 0; self.never_ready = False
        self.on_start = None; self.busy_jobs = 0
        self.provider_root = inst['old_root']

    def runtime_status(self, config_path):
        cfg = json.loads(Path(config_path).read_text())
        up = self.runner and not self.never_ready
        return {'extension_version': cfg['extension_version'],
                'native': {'focus': {'status': 'online' if up else 'offline', 'client_id': cfg['client_id'],
                                     'active_jobs': self.busy_jobs}},
                'provider': {'status': 'ready' if up else 'unavailable'}}

    def active_work(self, config_path):
        return list(self.active)

    def systemctl(self, *args):
        self.calls.append(('systemctl',) + args)
        if args[0] == 'stop':
            self.runner = False
        elif args[0] == 'start':
            self.runner = True
            text = self.inst['runner'].read_text()
            self.provider_root = text.split('"python -B ')[1].split(deploy.PROVIDER_SUFFIX)[0]
            if self.on_start:
                self.on_start()

    def tunnel(self, *args, secret=None):
        shown = tuple('[SECRET]' if value == SECRET else value for value in args)
        self.calls.append(('tunnel',) + shown)
        if args[0] == 'stop' and not self.stuck_tunnel:
            self.tunnel_alive = False
        elif args[0] == 'connect':
            self.tunnel_alive = True
            if self.connect_exit:
                deploy.fail('TUNNEL_COMMAND_FAILED', 'tunnel-client failed', exit_code=self.connect_exit)

    def tunnel_status(self, alias):
        return {'process_running': self.tunnel_alive, 'healthz': 200 if self.tunnel_alive else None,
                'readyz': 200 if self.tunnel_alive else None, 'tunnel_id': self.inst['tunnel_id']}

    def processes(self):
        if not self.runner:
            return []
        return [{'pid': 10, 'ppid': 1, 'command': 'webcodex-runner --config ' + str(self.inst['runner'])},
                {'pid': 11, 'ppid': 10, 'command': 'python -B ' + self.provider_root + deploy.PROVIDER_SUFFIX}]

    def sleep(self, seconds):
        pass


@pytest.fixture(scope='module')
def release(tmp_path_factory):
    store = tmp_path_factory.mktemp('releases')
    return build_release(ROOT, store)


@pytest.fixture
def inst(tmp_path, release):
    project, state, config_dir = tmp_path / 'project', tmp_path / 'state', tmp_path / 'config'
    for path in (project / 'reviews', state, config_dir, tmp_path / 'units/runner.service.d', tmp_path / 'profiles'):
        path.mkdir(parents=True)
    old_root = str(tmp_path / 'releases-old/paper-studio-0.5.4-dev-0000000000000000')
    config = {'schema_version': 1, 'software_id': 'webcodex-paper-studio', 'extension_version': '0.5.4-dev',
              'instance_id': 'fixture-instance', 'client_id': 'fixture-instance', 'project_id': 'fixture-instance',
              'project_root': str(project), 'artifact_root': str(project / 'builds'),
              'artifact_layout': 'project-builds-v1', 'state_root': str(state / 'paper-studio-state'),
              'native_project': 'agent:fixture-instance:project', 'native_artifact_project': 'agent:fixture-instance:artifacts',
              'writable_roots': ['manuscript/old_candidate.tex', 'reviews', 'versions'],
              'readonly_roots': ['builds'],
              'drive_source_sync': {'enabled': True, 'root_folder_id': '1' + 'A' * 32, 'project_name': 'Fixture',
                                    'include': ['README.md'], 'reviews_dir': 'reviews'},
              'release': {'version': '0.5.4-dev', 'release_id': 'paper-studio-0.5.4-dev-0000000000000000',
                          'source_sha256': '0' * 64, 'manifest_sha256': '0' * 64, 'git_commit': None,
                          'manifest_path': old_root + '/manifest.json'}}
    config_path = config_dir / 'fixture-instance.json'; config_path.write_bytes(deploy.json_bytes(config))
    config_path.chmod(0o600)
    runner = state / 'runner.toml'
    runner.write_text('client_id = "fixture-instance"\n[[plugins]]\ncommand = "python -B ' + old_root
                      + deploy.PROVIDER_SUFFIX + ' --config ' + str(config_path) + '"\n')
    runner.chmod(0o600)
    wrapper = state / 'wrapper.py'
    wrapper.write_text("import sys\nsys.path.insert(0, %r)\nsys.path.insert(0, %r)\nEXACT = {'manuscript/old_candidate.tex'}\n"
                       % (old_root + '/paper-studio', old_root))
    wrapper.chmod(0o600)
    tunnel_id = 'tunnel_' + 'a' * 32
    profile_file = tmp_path / 'profiles/fixture-alias.yaml'
    profile_file.write_text('control_plane:\n  tunnel_id: ' + tunnel_id + '\n  api_key: ' + SECRET
                            + '\nmcp:\n  commands:\n  - command: python ' + str(wrapper) + '\n')
    profile_file.chmod(0o600)
    other = config_dir / 'other-instance.json'; other.write_text('{"untouched": true}\n')
    project_decl = project / 'PROJECT.yaml'
    project_decl.write_bytes(deploy.json_bytes({'writable_scopes': ['manuscript/old_candidate.tex', 'reviews']}))
    project_decl.chmod(0o644)
    profile = {'schema': deploy.PROFILE_SCHEMA, 'instance_id': 'fixture-instance', 'config_path': str(config_path),
               'backup_root': str(state / 'deployments'), 'runner_service': 'fixture-runner.service',
               'runner_config': str(runner),
               'tunnel': {'alias': 'fixture-alias', 'profile_path': str(profile_file), 'tunnel_id': tunnel_id},
               'release_bindings': [{'path': str(runner), 'format': 'toml', 'occurrences': 1},
                                    {'path': str(wrapper), 'format': 'python', 'occurrences': 2}],
               'guard_files': [str(other)], 'readiness': {'attempts': 3, 'interval_seconds': 0}}
    profile_path = tmp_path / 'profile.json'; profile_path.write_bytes(deploy.json_bytes(profile))
    changes = {'schema': deploy.CHANGES_SCHEMA, 'summary': 'Include AGENTS.md; freeze the old candidate', 'daemon_reload': True,
               'files': [{'path': str(config_path), 'format': 'json', 'ops': [
                             {'op': 'append', 'pointer': '/drive_source_sync/include', 'value': 'AGENTS.md'},
                             {'op': 'remove', 'pointer': '/writable_roots', 'value': 'manuscript/old_candidate.tex'},
                             {'op': 'append', 'pointer': '/readonly_roots', 'value': 'manuscript/old_candidate.tex'}]},
                         {'path': str(project_decl), 'format': 'json', 'ops': [
                             {'op': 'remove', 'pointer': '/writable_scopes', 'value': 'manuscript/old_candidate.tex'}]},
                         {'path': str(wrapper), 'format': 'text', 'ops': [
                             {'op': 'replace', 'old': "EXACT = {'manuscript/old_candidate.tex'}", 'new': 'EXACT = set()', 'count': 1}]},
                         {'path': str(tmp_path / 'units/runner.service.d/60-fixture.conf'), 'format': 'text',
                          'content': '[Service]\nEnvironment=FIXTURE=1\n'}]}
    changes_path = tmp_path / 'changes.json'; changes_path.write_bytes(deploy.json_bytes(changes))
    return {'tmp': tmp_path, 'profile': profile, 'profile_path': profile_path, 'changes_path': changes_path,
            'config': config_path, 'runner': runner, 'wrapper': wrapper, 'tunnel_profile': profile_file,
            'project_decl': project_decl, 'dropin': tmp_path / 'units/runner.service.d/60-fixture.conf',
            'other': other, 'old_root': old_root, 'tunnel_id': tunnel_id, 'release': release}


def snapshot(inst):
    names = ['config', 'runner', 'wrapper', 'tunnel_profile', 'project_decl', 'other']
    return {name: inst[name].read_bytes() for name in names}


def make_plan(inst, deployment_id='fixture-r01', with_release=True, with_changes=True):
    release = inst['release']
    plan, _ = deploy.compute(deploy.load_profile(inst['profile_path']), deployment_id=deployment_id,
                             release_path=release['path'] if with_release else None,
                             release_sha256=release['release_sha256'] if with_release else None,
                             changes=deploy.load_changes(inst['changes_path']) if with_changes else None,
                             profile_path=inst['profile_path'], changes_path=inst['changes_path'] if with_changes else None)
    path = inst['tmp'] / (deployment_id + '-plan.json'); path.write_bytes(deploy.json_bytes(plan))
    return plan, path


def error_of(call, *args, **kwargs):
    with pytest.raises(deploy.DeployError) as error:
        call(*args, **kwargs)
    return error.value


@pytest.mark.parametrize('mismatched_pointer', [False, True])
def test_registered_release_path_supports_upgrade_and_subsequent_start(inst, mismatched_pointer):
    original_root = Path(inst['release']['path'])
    previous_root = inst['tmp'] / 'previous-releases' / original_root.name
    shutil.copytree(original_root, previous_root)
    config = json.loads(inst['config'].read_bytes())
    _, manifest, identity = deploy._release_identity(str(previous_root), None)
    config['extension_version'] = manifest['version']
    config['release'] = {**identity, 'path': str(original_root if mismatched_pointer else previous_root)}
    inst['config'].write_bytes(deploy.json_bytes(config))
    for name in ('runner', 'wrapper'):
        text = inst[name].read_text()
        inst[name].write_text(text.replace(inst['old_root'], str(previous_root)))
    inst['old_root'] = str(previous_root)
    before = snapshot(inst)
    if mismatched_pointer:
        error = error_of(make_plan, inst, with_changes=False)
        assert error.code == 'RELEASE_PATH_MISMATCH'
        assert snapshot(inst) == before
        return
    plan, path = make_plan(inst, with_changes=False)
    host = FakeHost(inst)
    starts = []

    def registered_startup():
        selected = json.loads(inst['config'].read_bytes())['release']['path']
        assert (Path(selected) / 'paper-studio/paper_studio/gateway/main.py').is_file()
        starts.append(selected)

    host.on_start = registered_startup
    result = deploy.apply(inst['profile_path'], path, authorized=True, host=host)
    assert result['status'] == 'deployed'
    host.systemctl('start', inst['profile']['runner_service'])
    assert starts == [str(original_root), str(original_root)]
    selected = json.loads(inst['config'].read_bytes())['release']
    assert selected['path'] == str(original_root)
    assert selected['manifest_path'] == str(original_root / 'manifest.json')


def test_plan_reads_only_and_never_exposes_the_tunnel_key(inst):
    before = snapshot(inst)
    plan, path = make_plan(inst)
    assert snapshot(inst) == before and not inst['dropin'].exists()
    assert SECRET not in path.read_text()
    files = {Path(entry['path']).name: entry for entry in plan['files']}
    assert set(files) == {'fixture-instance.json', 'runner.toml', 'wrapper.py', 'PROJECT.yaml', '60-fixture.conf'}
    assert files['60-fixture.conf']['before_sha256'] is None and plan['daemon_reload'] is True
    assert files['PROJECT.yaml']['mode'] == oct(0o644)
    assert str(inst['tunnel_profile']) in plan['guards'] and str(inst['other']) in plan['guards']
    config_diff = files['fixture-instance.json']['diff']
    assert '"AGENTS.md"' in config_diff and inst['release']['release_id'] in config_diff
    assert plan['release']['previous_root'] == inst['old_root']
    again, _ = make_plan(inst, deployment_id='fixture-r01')
    assert again['plan_sha256'] == plan['plan_sha256']


def test_plan_refuses_unexpected_bindings_and_precondition_drift(inst):
    profile = deploy.load_profile(inst['profile_path'])
    profile['release_bindings'][1]['occurrences'] = 3
    assert error_of(deploy.compute, profile, deployment_id='x', release_path=inst['release']['path'],
                    release_sha256=inst['release']['release_sha256']).code == 'CHANGE_PRECONDITION'
    changes = deploy.load_changes(inst['changes_path'])
    changes['files'][0]['ops'][0]['value'] = 'README.md'
    assert error_of(deploy.compute, deploy.load_profile(inst['profile_path']), deployment_id='x',
                    changes=changes).code == 'CHANGE_PRECONDITION'
    changes = deploy.load_changes(inst['changes_path'])
    changes['files'][2]['ops'][0]['count'] = 2
    assert error_of(deploy.compute, deploy.load_profile(inst['profile_path']), deployment_id='x',
                    changes=changes).code == 'CHANGE_PRECONDITION'
    broken = deploy.load_changes(inst['changes_path'])
    broken['files'] = [{'path': str(inst['config']), 'format': 'json', 'ops': [
        {'op': 'set', 'pointer': '/instance_id', 'expect': 'fixture-instance', 'value': 'bad id!'}]}]
    assert error_of(deploy.compute, deploy.load_profile(inst['profile_path']), deployment_id='x',
                    changes=broken).code == 'CONFIG_INVALID'
    rebind = deploy.load_changes(inst['changes_path'])
    rebind['files'] = [{'path': str(inst['config']), 'format': 'json', 'ops': [
        {'op': 'set', 'pointer': '/project_root', 'expect': json.loads(inst['config'].read_text())['project_root'],
         'value': str(inst['tmp'])}]}]
    assert error_of(deploy.compute, deploy.load_profile(inst['profile_path']), deployment_id='x',
                    changes=rebind).code == 'CHANGE_PRECONDITION'


def test_apply_requires_authorization_and_a_current_plan(inst):
    _, plan_path = make_plan(inst)
    host = FakeHost(inst)
    assert error_of(deploy.apply, inst['profile_path'], plan_path, host=host).code == 'AUTHORIZATION_REQUIRED'
    inst['wrapper'].write_text(inst['wrapper'].read_text() + '# later local edit\n')
    assert error_of(deploy.apply, inst['profile_path'], plan_path, authorized=True, host=host).code == 'PLAN_STALE'
    assert host.calls == []


def test_apply_blocks_on_active_work_before_touching_services(inst):
    _, plan_path = make_plan(inst)
    host = FakeHost(inst); host.active = [{'project_id': 'fixture-instance', 'build_id': 'rb_x', 'status': 'running'}]
    assert error_of(deploy.apply, inst['profile_path'], plan_path, authorized=True, host=host).code == 'DEPLOY_BLOCKED'
    host = FakeHost(inst); host.busy_jobs = 1
    assert error_of(deploy.apply, inst['profile_path'], plan_path, authorized=True, host=host).code == 'DEPLOY_BLOCKED'
    assert host.calls == [] and not (Path(inst['profile']['backup_root']) / 'fixture-r01').exists()


def test_apply_switches_release_and_change_set_with_backups_and_readiness(inst):
    before = snapshot(inst)
    plan, plan_path = make_plan(inst)
    host = FakeHost(inst)
    record = deploy.apply(inst['profile_path'], plan_path, authorized=True, host=host,
                          evidence_dir=inst['tmp'] / 'evidence')
    assert record['status'] == 'deployed'
    release_root = inst['release']['path']
    assert release_root + deploy.PROVIDER_SUFFIX in inst['runner'].read_text()
    assert inst['wrapper'].read_text().count(release_root) == 2 and 'EXACT = set()' in inst['wrapper'].read_text()
    config = json.loads(inst['config'].read_text())
    assert config['release']['release_id'] == inst['release']['release_id']
    assert 'AGENTS.md' in config['drive_source_sync']['include']
    assert 'manuscript/old_candidate.tex' in config['readonly_roots']
    assert stat.S_IMODE(inst['project_decl'].stat().st_mode) == 0o644
    assert inst['dropin'].read_text() == '[Service]\nEnvironment=FIXTURE=1\n'
    assert inst['tunnel_profile'].read_bytes() == before['tunnel_profile'] and inst['other'].read_bytes() == before['other']
    order = [call[:2] for call in host.calls]
    assert order == [('tunnel', 'stop'), ('systemctl', 'stop'), ('systemctl', 'daemon-reload'),
                     ('systemctl', 'start'), ('tunnel', 'connect')]
    assert record['observations']['remote']['provider_process_release'] is True
    backup = Path(record['backup_directory'])
    assert stat.S_IMODE(backup.stat().st_mode) == 0o700
    for change in record['changes']:
        if change['backup']:
            saved = Path(change['backup'])
            assert stat.S_IMODE(saved.stat().st_mode) == 0o600
            assert deploy.digest(saved.read_bytes()) == change['before_sha256']
    text = (backup / 'deployment.json').read_text() + (inst['tmp'] / 'evidence/fixture-r01-deployment.json').read_text()
    assert SECRET not in text and SECRET not in json.dumps(host.calls)
    assert error_of(deploy.apply, inst['profile_path'], plan_path, authorized=True, host=FakeHost(inst)).code in {
        'PLAN_STALE', 'ALREADY_DEPLOYED'}


def test_readiness_failure_restores_every_file_and_previous_services(inst):
    before = snapshot(inst)
    _, plan_path = make_plan(inst)
    host = FakeHost(inst)

    def fail_new_release():
        host.never_ready = release_marker in inst['runner'].read_text()
    release_marker = inst['release']['path']
    host.on_start = fail_new_release
    error = error_of(deploy.apply, inst['profile_path'], plan_path, authorized=True, host=host)
    assert error.code == 'READINESS_FAILED'
    assert snapshot(inst) == before and not inst['dropin'].exists()
    record = json.loads((Path(inst['profile']['backup_root']) / 'fixture-r01/deployment.json').read_text())
    assert record['status'] == 'rolled_back' and record['error']['code'] == 'READINESS_FAILED'
    assert record['restored_observation']['ready'] is True
    assert host.provider_root == inst['old_root']
    assert [call[1] for call in host.calls].count('connect') == 1


def test_concurrent_edit_after_write_stops_automatic_restore(inst):
    _, plan_path = make_plan(inst)
    host = FakeHost(inst)

    def edit_and_fail():
        if inst['release']['path'] in inst['runner'].read_text():
            host.never_ready = True
            inst['wrapper'].write_text(inst['wrapper'].read_text() + '# someone else edited\n')
    host.on_start = edit_and_fail
    assert error_of(deploy.apply, inst['profile_path'], plan_path, authorized=True, host=host).code == 'READINESS_FAILED'
    record = json.loads((Path(inst['profile']['backup_root']) / 'fixture-r01/deployment.json').read_text())
    assert record['status'] == 'rollback_failed' and record['restore_error']['code'] == 'ROLLBACK_BLOCKED'
    assert '# someone else edited' in inst['wrapper'].read_text()


def test_a_tunnel_that_did_not_stop_never_gets_a_second_client(inst):
    _, plan_path = make_plan(inst)
    host = FakeHost(inst); host.stuck_tunnel = True
    assert error_of(deploy.apply, inst['profile_path'], plan_path, authorized=True, host=host).code == 'TUNNEL_STILL_RUNNING'
    assert not any(call[1] == 'connect' for call in host.calls)
    record = json.loads((Path(inst['profile']['backup_root']) / 'fixture-r01/deployment.json').read_text())
    assert record['status'] == 'rollback_failed' and record['restore_error']['code'] == 'TUNNEL_STILL_RUNNING'
    # Files were still put back; only the Tunnel state needs a person to look.
    assert record['restore_progress']['files_restored'] is True and record['restore_progress']['local_ready'] is True


def test_a_failed_first_stop_changes_nothing_and_restarts_nothing(inst):
    before = snapshot(inst)
    _, plan_path = make_plan(inst)
    host = FakeHost(inst)
    original = host.tunnel

    def refuse_stop(*args, secret=None):
        if args[0] == 'stop':
            host.calls.append(('tunnel', 'stop'))
            deploy.fail('TUNNEL_COMMAND_FAILED', 'tunnel-client failed', exit_code=1)
        return original(*args, secret=secret)
    host.tunnel = refuse_stop
    assert error_of(deploy.apply, inst['profile_path'], plan_path, authorized=True, host=host).code == 'TUNNEL_COMMAND_FAILED'
    assert host.calls == [('tunnel', 'stop')] and snapshot(inst) == before
    record = json.loads((Path(inst['profile']['backup_root']) / 'fixture-r01/deployment.json').read_text())
    assert record['status'] == 'failed_before_change'


def test_connect_exit_code_is_reconciled_by_observing_the_same_alias(inst):
    _, plan_path = make_plan(inst)
    host = FakeHost(inst); host.connect_exit = 2
    assert deploy.apply(inst['profile_path'], plan_path, authorized=True, host=host)['status'] == 'deployed'
    assert [call[1] for call in host.calls].count('connect') == 1


def test_manual_rollback_restores_backups_once(inst):
    before = snapshot(inst)
    _, plan_path = make_plan(inst)
    deploy.apply(inst['profile_path'], plan_path, authorized=True, host=FakeHost(inst))
    record_path = Path(inst['profile']['backup_root']) / 'fixture-r01/deployment.json'
    host = FakeHost(inst); host.provider_root = inst['release']['path']
    assert error_of(deploy.rollback, record_path, host=host).code == 'AUTHORIZATION_REQUIRED'
    result = deploy.rollback(record_path, authorized=True, host=host)
    assert result['status'] == 'rolled_back' and snapshot(inst) == before and not inst['dropin'].exists()
    assert host.provider_root == inst['old_root']
    assert error_of(deploy.rollback, record_path, authorized=True, host=FakeHost(inst)).code in {
        'ROLLBACK_BLOCKED', 'DEPLOYMENT_EXISTS'}


def test_rollback_refuses_files_changed_after_deployment(inst):
    _, plan_path = make_plan(inst)
    deploy.apply(inst['profile_path'], plan_path, authorized=True, host=FakeHost(inst))
    inst['project_decl'].write_text(inst['project_decl'].read_text() + '\n')
    record_path = Path(inst['profile']['backup_root']) / 'fixture-r01/deployment.json'
    assert error_of(deploy.rollback, record_path, authorized=True, host=FakeHost(inst)).code == 'ROLLBACK_BLOCKED'


def test_tunnel_profile_binding_may_change_only_the_command(inst):
    profile = deploy.load_profile(inst['profile_path'])
    text = inst['tunnel_profile'].read_text()
    inst['tunnel_profile'].write_text(text.replace('python ' + str(inst['wrapper']),
                                                   'python ' + inst['old_root'] + '/gateway.py'))
    profile['release_bindings'].append({'path': str(inst['tunnel_profile']), 'format': 'tunnel_profile', 'occurrences': 1})
    plan, _ = deploy.compute(profile, deployment_id='x3-style', release_path=inst['release']['path'],
                             release_sha256=inst['release']['release_sha256'])
    entry = next(e for e in plan['files'] if e['path'] == str(inst['tunnel_profile']))
    assert entry['diff'].startswith('suppressed') and SECRET not in json.dumps(plan)
    inst['tunnel_profile'].write_text(inst['tunnel_profile'].read_text().replace(
        'tunnel_id: ', 'note: ' + inst['old_root'] + '\n  tunnel_id: '))
    profile['release_bindings'][-1]['occurrences'] = 2
    assert error_of(deploy.compute, profile, deployment_id='x3-bad', release_path=inst['release']['path'],
                    release_sha256=inst['release']['release_sha256']).code == 'CHANGE_PRECONDITION'


def test_readiness_requires_the_new_provider_process(inst):
    profile = deploy.load_profile(inst['profile_path'])
    host = FakeHost(inst)
    assert deploy.observe(profile, host)['ready'] is True
    observed = deploy.observe(profile, host, release_root=inst['release']['path'])
    assert observed['ready'] is False and observed['provider_process_release'] is False
    host.tunnel_alive = False
    assert deploy.observe(profile, host)['ready'] is False


def test_plan_diffs_redact_inline_secret_values(inst):
    runner = inst['runner']
    # Put the secret directly beside the changed line so it would fall inside the diff context.
    runner.write_text(runner.read_text().replace('[[plugins]]\n', '[[plugins]]\ntoken = "' + SECRET + '"\n'))
    plan, path = make_plan(inst, deployment_id='fixture-redact', with_changes=False)
    diff = next(e for e in plan['files'] if e['path'] == str(runner))['diff']
    assert SECRET not in path.read_text() and inst['release']['path'] in diff
    assert deploy.redact('token = "abcdefghijkl"') == 'token = "[REDACTED]"'
    assert deploy.redact('"reader": "/srv/fixture/paper-readonly-token"') == '"reader": "/srv/fixture/paper-readonly-token"'
    assert deploy.redact('    if name=="x":token=edit_token(args)') == '    if name=="x":token=edit_token(args)'


class RuntimeShapeHost(FakeHost):
    """Exercise the real status adapter while keeping every host action fake."""
    tunnel_status = deploy.SystemHost.tunnel_status


def runtime_shape(host, identity):
    return {'process_running': host.tunnel_alive, 'runtime_state': 'running', **identity,
            'local': {'effective_health': {
                'healthz': {'status': 200 if host.tunnel_alive else None},
                'readyz': {'status': 200 if host.tunnel_alive else None}}}}


@pytest.mark.parametrize('shape', ['top_level', 'legacy', 'both'])
def test_system_host_accepts_current_and_legacy_runtime_identity(inst, monkeypatch, shape):
    from management import paper_tunnels
    host = RuntimeShapeHost(inst); identity = {}
    if shape in {'top_level', 'both'}:
        identity['tunnel_id'] = inst['tunnel_id']
    if shape in {'legacy', 'both'}:
        identity['tunnel'] = {'id': inst['tunnel_id']}
    seen = []
    def status(alias):
        seen.append(alias)
        return runtime_shape(host, identity)
    monkeypatch.setattr(paper_tunnels, 'runtime_status', status)
    observed = deploy.observe(inst['profile'], host)
    assert observed['ready'] is True
    assert observed['tunnel'] == {'process_running': True, 'healthz': 200, 'readyz': 200,
                                  'tunnel_id': inst['tunnel_id'], 'error': None}
    assert seen == ['fixture-alias'] and host.calls == []


@pytest.mark.parametrize('identity,error_code', [
    ({}, None),
    ({'tunnel_id': 'tunnel_' + 'b' * 32}, None),
    ({'tunnel': {'id': 'tunnel_' + 'b' * 32}}, None),
    ({'tunnel_id': 'tunnel_' + 'a' * 32, 'tunnel': {'id': 'tunnel_' + 'b' * 32}}, 'TUNNEL_IDENTITY_CONFLICT'),
    ({'tunnel_id': 'tunnel_' + 'b' * 32, 'tunnel': {'id': 'tunnel_' + 'a' * 32}}, 'TUNNEL_IDENTITY_CONFLICT'),
    ({'tunnel_id': 'invalid'}, 'TUNNEL_IDENTITY_INVALID'),
    ({'tunnel_id': 'tunnel_' + 'a' * 32, 'tunnel': {'id': 'invalid'}}, 'TUNNEL_IDENTITY_INVALID'),
    ({'tunnel_id': 'tunnel_' + 'a' * 32, 'tunnel': 'invalid'}, 'TUNNEL_STATUS_INVALID'),
])
def test_runtime_identity_missing_wrong_or_conflicting_never_passes_readiness(inst, monkeypatch, identity, error_code):
    from management import paper_tunnels
    host = RuntimeShapeHost(inst)
    monkeypatch.setattr(paper_tunnels, 'runtime_status', lambda alias: runtime_shape(host, identity))
    observed = deploy.observe(inst['profile'], host)
    assert observed['ready'] is False and host.calls == []
    assert observed['tunnel'].get('error') == error_code
    assert error_of(deploy.wait_ready, inst['profile'], host).code == 'READINESS_FAILED'


def test_runtime_status_nonobject_is_rejected_without_exposing_raw_data(monkeypatch):
    from management import paper_tunnels
    monkeypatch.setattr(paper_tunnels, 'runtime_status', lambda alias: [SECRET])
    error = error_of(deploy.SystemHost().tunnel_status, 'fixture-alias')
    assert error.code == 'TUNNEL_STATUS_INVALID' and SECRET not in json.dumps(error.as_dict())


@pytest.mark.parametrize('shape', ['top_level', 'legacy'])
def test_runtime_shape_adapter_supports_apply_and_manual_rollback(inst, monkeypatch, shape):
    from management import paper_tunnels
    before = snapshot(inst); _, plan_path = make_plan(inst)
    host = RuntimeShapeHost(inst)
    identity = ({'tunnel_id': inst['tunnel_id']} if shape == 'top_level'
                else {'tunnel': {'id': inst['tunnel_id']}})
    monkeypatch.setattr(paper_tunnels, 'runtime_status', lambda alias: runtime_shape(host, identity))
    record = deploy.apply(inst['profile_path'], plan_path, authorized=True, host=host)
    assert record['status'] == 'deployed' and record['observations']['remote']['ready'] is True
    record_path = Path(record['backup_directory']) / 'deployment.json'
    restored = deploy.rollback(record_path, authorized=True, host=host)
    assert restored['status'] == 'rolled_back' and restored['observation']['ready'] is True
    assert snapshot(inst) == before and not inst['dropin'].exists()
    assert [call[1] for call in host.calls].count('connect') == 2


def test_conflicting_runtime_identity_causes_apply_failure_and_automatic_rollback(inst, monkeypatch):
    from management import paper_tunnels
    before = snapshot(inst); _, plan_path = make_plan(inst)
    host = RuntimeShapeHost(inst)
    def status(alias):
        identity = {'tunnel_id': inst['tunnel_id']}
        if host.provider_root == inst['release']['path']:
            identity['tunnel'] = {'id': 'tunnel_' + 'b' * 32}
        return runtime_shape(host, identity)
    monkeypatch.setattr(paper_tunnels, 'runtime_status', status)
    error = error_of(deploy.apply, inst['profile_path'], plan_path, authorized=True, host=host)
    assert error.code == 'READINESS_FAILED'
    assert error.details['last']['tunnel']['error'] == 'TUNNEL_IDENTITY_CONFLICT'
    record = json.loads((Path(inst['profile']['backup_root']) / 'fixture-r01/deployment.json').read_text())
    assert record['status'] == 'rolled_back' and record['restored_observation']['ready'] is True
    assert snapshot(inst) == before and not inst['dropin'].exists()


def test_enable_job_index_imports_history_before_runner_restarts_and_reconciles_after_rollback(inst):
    from paper_studio.provider import job_index
    from paper_studio.security.policy import builds_root, load_config

    config = load_config(inst['config'])
    changes = {'schema': deploy.CHANGES_SCHEMA, 'summary': 'Enable indexed job lookup',
               'files': [{'path': str(inst['config']), 'format': 'json', 'ops': [
                   {'op': 'set', 'pointer': '/job_index', 'expect_absent': True, 'value': {'enabled': True}}]}]}
    inst['changes_path'].write_bytes(deploy.json_bytes(changes))
    host = FakeHost(inst)

    def old_job(number):
        build_id = 'rb_' + format(number, '024x')
        root = builds_root(config) / build_id
        root.mkdir(parents=True)
        (root / 'status.json').write_bytes(deploy.json_bytes({
            'build_id': build_id, 'project_id': config['project_id'], 'kind': 'tex', 'status': 'completed'}))

    old_job(1)
    for n in (1, 2):
        _, plan = make_plan(inst, 'index-attempt-' + str(n), with_release=False)
        host.on_start = lambda: job_index.active_ids(load_config(inst['config']))
        receipt = deploy.apply(inst['profile_path'], plan, authorized=True, host=host)
        result, = receipt['observations']['job_indexes_imported']
        assert result['jobs'] == n and result['reconciled'] == (n == 2)
        if n == 1:
            host.on_start = None
            deploy.rollback(Path(receipt['backup_directory']) / 'deployment.json', authorized=True, host=host)
            old_job(2)
