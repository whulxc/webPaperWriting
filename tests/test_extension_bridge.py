from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from paper_studio.gateway import extension_bridge as bridge
from paper_studio.gateway.main import Gateway as ActualGateway
from paper_studio.gateway.protocol import MODERN_VERSION, VERSION_KEY, CAPABILITIES_KEY, SERVER_KEY
from paper_studio.security.policy import StudioError


CFG = {'project_id': 'paper', 'native_project': 'agent:runner:paperwriting',
       'project_root': '/isolated/PaperWriting', 'client_id': 'runner',
       'provider_id': 'paper-studio', '_config_revision': 'generation-1'}


class FakeGateway:
    def __init__(self, config_path):
        self.path = config_path
        self.resources = {}
        self.calls = []
        self.native = []
        self.current_cfg = deepcopy(CFG)

    def cfg(self):
        return self.current_cfg

    def handle(self, message):
        self.calls.append(message)
        if message['method'] == 'server/discover':
            return {'supportedVersions': [MODERN_VERSION, '2025-06-18'],
                    'capabilities': {'tools': {}, 'resources': {}}}
        if message['method'] == 'resources/read':
            return {'contents': [{'uri': message['params']['uri'], 'text': 'issued artifact'}]}
        return {'content': [], 'structuredContent': {'tool': message['params']['name'],
                'arguments': message['params'].get('arguments', {})}, 'isError': False}

    def client(self, cfg, role):
        assert role == 'builder'
        return SimpleNamespace(call=self.plugin_call)

    def plugin_call(self, name, args):
        assert name == 'plugin_tool'
        self.native.append(deepcopy(args))
        if args['action'] == 'list':
            value = {'plugin': 'paper-studio', 'tools': [
                {'name': 'paper_tex_build_submit'}, {'name': 'paper_version_derive'},
                {'name': 'paper_zotero_manage'}], 'toolCount': 3}
        elif args['action'] == 'describe':
            value = {'runner': 'runner', 'plugin': 'paper-studio',
                     'tool': {'name': args['tool']}, 'binding': 'wc_pbind_observed'}
        else:
            value = {'accepted': True, 'build_id': 'rb_test'}
        return {'structuredContent': value}

    @staticmethod
    def unwrap(raw):
        return ActualGateway.unwrap(raw)


@pytest.fixture
def extension(monkeypatch):
    monkeypatch.setattr(bridge, 'Gateway', FakeGateway)
    calls = []
    legacy_tool = {'name': 'call_runtime_tool', 'inputSchema': {'properties': {
        'tool': {'enum': ['read_files', 'plugin_tool']}}}}

    def legacy(message):
        calls.append(deepcopy(message))
        if message['method'] == 'resources/read' and message['params']['uri'] != 'native://legacy-issued':
            return [{'jsonrpc': '2.0', 'id': message.get('id'), 'error': {
                'code': -32001, 'message': 'Only an artifact URI observed from this Native connection may be read.'}}]
        result = {'tools': [deepcopy(legacy_tool), {'name': 'read_files'}]} if message['method'] == 'tools/list' else {'legacy': True}
        return [{'jsonrpc': '2.0', 'id': message.get('id'), 'result': result}]

    state = {'policy_calls': 0}

    def policy():
        state['policy_calls'] += 1

    base = SimpleNamespace(forward=legacy, policy=policy)
    extension = bridge.ExtensionBridge(base, 'private-config-ref')
    return extension, calls, state


def call(name, args, request_id=1):
    message = {'jsonrpc': '2.0', 'method': 'tools/call',
               'params': {'name': name, 'arguments': args}}
    if request_id is not None:
        message['id'] = request_id
    return message


def error_code(reply):
    return reply[0]['result']['structuredContent']['error']['code']


def test_catalog_reuses_legacy_and_exposes_only_installed_subset(extension):
    ext, calls, state = extension
    result = ext.forward({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/list'})[0]['result']
    names = {t['name'] for t in result['tools']}
    assert {'read_files', 'call_runtime_tool', 'paper_tex_build_submit', 'paper_source_sync'} <= names
    assert {'paper_capabilities', 'paper_zotero_manage', 'paper_version_derive'} <= names
    assert 'run_shell' not in names
    wrapper = next(t for t in result['tools'] if t['name'] == 'call_runtime_tool')
    assert 'paper_source_sync' in wrapper['inputSchema']['properties']['tool']['enum']
    assert 'Round3 build_start remains disabled' in result['instructions']
    assert len(calls) == 1 and state['policy_calls'] == 1


def test_attach_keeps_legacy_entrypoint(extension):
    ext, calls, _ = extension
    result = bridge.attach(ext.base, 'private-config-ref')(call('read_files', {'project': 'old'}))
    assert result[0]['result']['legacy'] and calls[-1]['params']['name'] == 'read_files'


def test_initialize_describes_current_builds_and_retains_legacy_handshake(extension):
    ext, calls, _ = extension
    reply = ext.forward({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                         'params': {'protocolVersion': '2025-06-18', 'capabilities': {}}})
    assert reply[0]['result']['legacy']
    assert 'Current trusted builds' in reply[0]['result']['instructions']
    assert calls[0]['method'] == 'initialize'


def test_manifest_returns_actual_schema_and_closed_fallback(extension):
    ext, calls, _ = extension
    value = ext.forward(call('tool_manifest', {'tool_name': 'paper_source_sync'}))[0]['result']['structuredContent']
    assert value['tool'] == bridge.BY_NAME['paper_source_sync']
    assert value['route']['fallback']['fixed_arguments'] == {'tool': 'paper_source_sync'}
    assert not calls


@pytest.mark.parametrize('tool', ['paper_zotero_manage', 'paper_version_derive', 'paper_invented'])
def test_unadmitted_paper_names_cannot_reach_gateway_or_native(extension, tool):
    ext, calls, _ = extension
    assert error_code(ext.forward(call(tool, {'project_id': 'paper'}))) == ('TOOL_DENIED' if tool=='paper_invented' else 'PERMISSION_DENIED')
    assert not ext.gateway.calls and not calls
    result=ext.forward(call('tool_manifest', {'tool_name': tool}))
    if tool=='paper_invented':assert error_code(result)=='TOOL_DENIED'
    else:assert result[0]['result']['structuredContent']['tool_name']==tool


def test_standard_profile_is_shared_by_extension_without_legacy_default(extension):
    from paper_studio.capabilities import PAPER_EDITOR_PROFILE
    ext, calls, _ = extension
    ext.gateway.current_cfg['admission_profile'] = PAPER_EDITOR_PROFILE
    reply = ext.forward(call('paper_zotero_manage', {'project_id': 'paper', 'action': 'status'}))
    assert reply[0]['result']['structuredContent']['tool'] == 'paper_zotero_manage'
    assert not calls
    assert 'admitted_tools' not in ext.config()


def test_standard_profile_keeps_explicit_extension_ceiling(extension):
    from paper_studio.capabilities import PAPER_EDITOR_PROFILE
    ext, calls, _ = extension
    ext.gateway.current_cfg.update(admission_profile=PAPER_EDITOR_PROFILE,
                                   admitted_tools=['paper_read_files'])
    reply = ext.forward(call('paper_zotero_manage', {'project_id': 'paper', 'action': 'status'}))
    assert error_code(reply) == 'PERMISSION_DENIED'
    assert not calls and not ext.gateway.calls


def test_cached_runtime_wrapper_routes_one_admitted_tool(extension):
    ext, calls, _ = extension
    reply = ext.forward(call('call_runtime_tool', {'tool': 'paper_source_sync',
                            'arguments': {'project_id': 'paper', 'action': 'status'}}))
    assert reply[0]['result']['structuredContent']['tool'] == 'paper_source_sync'
    assert not calls


def test_cached_wrapper_can_discover_and_describe_new_provider(extension):
    ext, calls, _ = extension
    reply = ext.forward(call('call_runtime_tool', {'tool': 'tool_manifest',
            'arguments': {'tool_name': 'paper_source_sync'}}))
    assert reply[0]['result']['structuredContent']['tool_name'] == 'paper_source_sync'
    reply = ext.forward(call('call_runtime_tool', {'tool': 'plugin_tool', 'arguments': {
            'action': 'describe', 'runner': 'runner', 'plugin': 'paper-studio',
            'tool': 'paper_tex_build_submit'}}))
    binding = reply[0]['result']['structuredContent']['binding']
    reply = ext.forward(call('call_runtime_tool', {'tool': 'plugin_tool', 'arguments': {
            'action': 'call', 'binding': binding, 'arguments': {'project_id': 'paper'}}}))
    assert reply[0]['result']['structuredContent']['accepted'] and not calls


@pytest.mark.parametrize('args', [
    {'tool': 'call_runtime_tool', 'arguments': {'tool': 'run_shell', 'arguments': {}}},
    {'tool': 'paper_source_sync', 'arguments': {}, 'extra': True},
    {'tool': 'paper_source_sync', 'arguments': 'command'},
])
def test_wrapper_recursion_and_extra_fields_fail_closed(extension, args):
    ext, calls, _ = extension
    assert error_code(ext.forward(call('call_runtime_tool', args))) == 'TOOL_DENIED'
    assert not calls and not ext.gateway.calls


@pytest.mark.parametrize('kind', ['rename', 'delete', 'shell', None])
def test_file_changes_preserve_create_edit_only(extension, kind):
    ext, calls, _ = extension
    args = {'project_id': 'paper', 'authorized': True, 'changes': [{'kind': kind, 'path': 'reviews/a'}]}
    assert error_code(ext.forward(call('paper_edit_files', args))) == 'WRITE_DENIED'
    assert not calls and not ext.gateway.calls


def test_project_is_not_inherited_for_other_project(extension):
    ext, _, _ = extension
    assert error_code(ext.forward(call('paper_source_sync', {'project_id': 'other', 'action': 'status'}))) == 'PROJECT_DENIED'
    assert not ext.gateway.calls


def test_only_observed_gateway_resources_use_shared_reader(extension):
    ext, calls, _ = extension
    ext.gateway.resources['native://issued'] = {'sha256': 'verified'}
    request = {'jsonrpc': '2.0', 'id': 3, 'method': 'resources/read', 'params': {'uri': 'native://issued'}}
    assert ext.forward(request)[0]['result']['contents'][0]['text'] == 'issued artifact'
    assert not calls
    request['params']['uri'] = 'file:///unobserved'
    assert ext.forward(request)[0]['error']['code'] == -32001
    assert calls[-1]['params']['uri'] == 'file:///unobserved'
    request['params']['uri'] = 'native://legacy-issued'
    assert ext.forward(request)[0]['result']['legacy']


def test_write_notifications_never_execute(extension):
    ext, calls, _ = extension
    assert ext.forward(call('paper_tex_build_submit', {'project_id': 'paper'}, request_id=None)) == []
    assert not ext.gateway.calls and not calls


def test_legacy_historical_plugin_stays_with_legacy_guard(extension):
    ext, calls, _ = extension
    args = {'action': 'describe', 'runner': 'runner', 'plugin': 'research-build', 'tool': 'build_start'}
    assert ext.forward(call('plugin_tool', args))[0]['result']['legacy']
    assert calls[-1]['params']['arguments'] == args
    assert not ext.gateway.native


def test_new_provider_list_filters_unadmitted_schema(extension):
    ext, calls, _ = extension
    reply = ext.forward(call('plugin_tool', {'action': 'list', 'runner': 'runner', 'plugin': 'paper-studio'}))
    value = reply[0]['result']['structuredContent']
    assert value['tools'] == [{'name': 'paper_tex_build_submit'}] and value['toolCount'] == 1
    assert not calls


def observe(ext, tool='paper_tex_build_submit'):
    return ext.forward(call('plugin_tool', {'action': 'describe', 'runner': 'runner',
                           'plugin': 'paper-studio', 'tool': tool}))[0]['result']['structuredContent']['binding']


def test_new_provider_call_uses_only_observed_project_binding(extension):
    ext, calls, _ = extension
    binding = observe(ext)
    reply = ext.forward(call('plugin_tool', {'action': 'call', 'binding': binding,
                            'arguments': {'project_id': 'paper', 'request_id': 'same'}}))
    assert reply[0]['result']['structuredContent']['accepted']
    assert not calls and len(ext.gateway.native) == 2
    assert error_code(ext.forward(call('plugin_tool', {'action': 'call', 'binding': binding,
                            'arguments': {'project_id': 'foreign'}}))) == 'PROJECT_DENIED'
    assert len(ext.gateway.native) == 2


def test_nested_provider_success_decodes_actual_payload_json(extension):
    ext, calls, _ = extension
    binding = observe(ext)
    result = {'accepted': True, 'build_id': 'rb_actual', 'status': 'queued'}
    provider = {'content': [{'type': 'text', 'text': 'Transport envelope'}],
                'structuredContent': {'paper_studio_payload_json': json.dumps(result)},
                'isError': False}
    ext.gateway.plugin_call = lambda *args: {'structuredContent': {
        'success': True, 'output': provider}}
    reply = ext.forward(call('plugin_tool', {'action': 'call', 'binding': binding,
                            'arguments': {'project_id': 'paper'}}))
    assert reply[0]['result']['isError'] is False
    assert reply[0]['result']['structuredContent'] == result and not calls


def test_nested_provider_failure_retains_error_state(extension):
    ext, calls, _ = extension
    binding = observe(ext)
    provider = {'content': [{'type': 'text', 'text': 'Frozen dependency changed'}],
                'structuredContent': {'error': {'code': 'REVISION_CONFLICT',
                    'message': 'Frozen dependency changed', 'details': {'path': 'figure.pdf'}}},
                'isError': True}
    ext.gateway.plugin_call = lambda *args: {'structuredContent': {
        'success': True, 'output': provider}}
    reply = ext.forward(call('plugin_tool', {'action': 'call', 'binding': binding,
                            'arguments': {'project_id': 'paper'}}))
    assert reply[0]['result']['isError'] is True
    assert error_code(reply) == 'REVISION_CONFLICT'
    assert reply[0]['result']['structuredContent']['error']['details']['path'] == 'figure.pdf'
    assert not calls


def test_nested_content_only_provider_failure_cannot_be_reported_as_success(extension):
    ext, calls, _ = extension
    binding = observe(ext)
    provider = {'content': [{'type': 'text', 'text': 'Provider refused'}], 'isError': True}
    ext.gateway.plugin_call = lambda *args: {'structuredContent': {
        'success': True, 'output': provider}}
    reply = ext.forward(call('plugin_tool', {'action': 'call', 'binding': binding,
                            'arguments': {'project_id': 'paper'}}))
    assert reply[0]['result']['isError'] is True and error_code(reply) == 'NATIVE_REJECTED'
    assert not calls


@pytest.mark.parametrize('args', [
    {'action': 'describe', 'runner': 'other', 'plugin': 'paper-studio', 'tool': 'paper_tex_build_submit'},
    {'action': 'describe', 'runner': 'runner', 'plugin': 'paper-studio', 'tool': 'paper_source_sync'},
    {'action': 'describe', 'runner': 'runner', 'plugin': 'paper-studio', 'tool': 'paper_version_derive'},
    {'action': 'install', 'runner': 'runner', 'plugin': 'paper-studio'},
])
def test_new_provider_rejects_foreign_host_only_and_management(extension, args):
    ext, calls, _ = extension
    reply = ext.forward(call('plugin_tool', args))
    assert reply[0]['result']['isError']
    assert not calls and not ext.gateway.native


def test_config_change_invalidates_observed_plugin_binding(extension):
    ext, _, _ = extension
    binding = observe(ext)
    ext.gateway.current_cfg['_config_revision'] = 'generation-2'
    assert error_code(ext.forward(call('plugin_tool', {'action': 'call', 'binding': binding,
                            'arguments': {'project_id': 'paper'}}))) == 'PROJECT_DENIED'
    assert len(ext.gateway.native) == 1


def test_existing_scope_policy_is_required_for_paper_routes(extension):
    ext, calls, _ = extension
    def denied():
        raise PermissionError('scope mismatch')
    ext.base.policy = denied
    reply = ext.forward(call('paper_runtime_status', {}))
    assert reply[0]['result']['isError'] and not ext.gateway.calls and not calls


MODERN_META = {VERSION_KEY: MODERN_VERSION, CAPABILITIES_KEY: {}}


def modern(message):
    return {**message, 'params': {**message.get('params', {}), '_meta': deepcopy(MODERN_META)}}


def test_modern_catalog_downgrades_native_request_and_encodes_outer_response(extension):
    ext, calls, _ = extension

    def native_http_shape(message):
        calls.append(deepcopy(message))
        if message.get('params', {}).get('_meta', {}).get(VERSION_KEY) == MODERN_VERSION:
            return [{'jsonrpc': '2.0', 'id': message['id'], 'error': {'code': -32001,
                'message': 'Header mismatch: mcp-protocol-version is required and must equal 2026-07-28',
                'data': {'http_status': 400}}}]
        return [{'jsonrpc': '2.0', 'id': message['id'], 'result': {'tools': [{'name': 'read_files'}]}}]

    ext.legacy_forward = native_http_shape
    request = {'jsonrpc': '2.0', 'id': 'catalog', 'method': 'tools/list'}
    result = ext.forward(modern(request))[0]['result']
    assert '_meta' not in calls[0]['params']
    assert result['resultType'] == 'complete' and result['ttlMs'] == 0 and result['cacheScope'] == 'private'
    assert result['_meta'][SERVER_KEY]['name'] == 'webcodex-paper-studio'
    assert 'paper_tex_build_submit' in {t['name'] for t in result['tools']}
    assert 'resultType' not in ext.forward(request)[0]['result']


def test_modern_native_read_preserves_data_without_passing_wire_metadata(extension):
    ext, calls, _ = extension
    payload = {'content': [{'type': 'text', 'text': 'Current manuscript'}], 'isError': False,
               'structuredContent': {'success': True, 'output': {'items': [{'output': {
                   'text': 'Current manuscript', 'read_revision': 1234}}]}}}

    def native(message):
        calls.append(deepcopy(message))
        assert '_meta' not in message['params']
        return [{'jsonrpc': '2.0', 'id': message['id'], 'result': deepcopy(payload)}]

    ext.legacy_forward = native
    request = modern(call('read_files', {'project': 'agent:runner:paperwriting',
                                        'items': [{'path': 'manuscript/main.tex'}]}))
    result = ext.forward(request)[0]['result']
    assert result['structuredContent'] == payload['structuredContent']
    assert result['resultType'] == 'complete' and result['_meta'][SERVER_KEY]['name'] == 'webcodex-paper-studio'
    assert calls[0]['params']['arguments'] == request['params']['arguments']


def test_modern_legacy_artifact_resource_retains_original_resource_guard(extension):
    ext, calls, _ = extension
    request = {'jsonrpc': '2.0', 'id': 'resource', 'method': 'resources/read',
               'params': {'uri': 'native://legacy-issued'}}
    assert ext.forward(modern(request))[0]['result']['resultType'] == 'complete'
    assert '_meta' not in calls[-1]['params']
    request['params']['uri'] = 'file:///unobserved'
    denied = ext.forward(modern(request))[0]
    assert denied['error']['code'] == -32001 and 'result' not in denied


@pytest.mark.parametrize('wire_request', [
    {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'},
    call('read_files', {'project': 'agent:runner:paperwriting'}),
    call('paper_runtime_status', {}),
])
def test_modern_required_metadata_is_checked_before_any_native_route(extension, wire_request):
    ext, calls, state = extension
    wire_request['params'] = {**wire_request.get('params', {}), '_meta': {VERSION_KEY: MODERN_VERSION}}
    result = ext.forward(wire_request)[0]
    assert result['error']['code'] == -32602 and 'result' not in result
    assert not calls and not ext.gateway.calls and state['policy_calls'] == 0


def test_modern_native_write_notification_cannot_execute(extension):
    ext, calls, state = extension
    assert ext.forward(modern(call('edit_project_files', {'project': 'paper', 'changes': []}, request_id=None))) == []
    assert not calls and not ext.gateway.calls and state['policy_calls'] == 0


def test_modern_native_errors_preserve_jsonrpc_error_identity(extension):
    ext, calls, _ = extension
    def native(message):
        calls.append(message)
        return [{'jsonrpc': '2.0', 'id': message['id'], 'error': {
            'code': -32001, 'message': 'Historical build start disabled', 'data': {'http_status': 403}}}]
    ext.legacy_forward = native
    result = ext.forward(modern(call('plugin_tool', {'action': 'describe', 'plugin': 'research-build',
        'runner': 'runner', 'tool': 'build_start'})))[0]
    assert result['id'] == 1 and result['error']['code'] == -32001
    assert result['error']['data'] == {'http_status': 403} and 'result' not in result
    assert '_meta' not in calls[-1]['params']


def test_modern_discovery_and_new_tool_share_one_protocol_boundary(extension):
    ext, calls, _ = extension
    discovery = ext.forward(modern({'jsonrpc': '2.0', 'id': 1, 'method': 'server/discover'}))[0]['result']
    assert MODERN_VERSION in discovery['supportedVersions'] and discovery['resultType'] == 'complete'
    result = ext.forward(modern(call('paper_runtime_status', {})))[0]['result']
    assert result['resultType'] == 'complete' and result['structuredContent']['tool'] == 'paper_runtime_status'
    assert not calls


def test_catalog_and_manifest_describe_instance_write_limits_without_changing_shared_schema(extension):
    ext, calls, _ = extension
    ext.gateway.current_cfg['writable_roots'] = ['manuscript/current.tex', 'reviews', 'figures/candidates']
    original = deepcopy(bridge.BY_NAME['paper_edit_files'])
    legacy_tools = [
        {'name': 'edit_project_files', 'description': 'Four current files and reviews only'},
        {'name': 'plugin_tool', 'description': 'all build starts disabled'},
    ]
    ext.legacy_forward = lambda message: [{'jsonrpc': '2.0', 'id': message['id'],
                                           'result': {'tools': deepcopy(legacy_tools)}}]
    catalog = ext.forward({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})[0]['result']
    tools = {tool['name']: tool for tool in catalog['tools']}
    for name in ('paper_edit_files', 'edit_project_files'):
        assert 'Create/edit only' in tools[name]['description']
        assert 'figures/candidates' in tools[name]['description']
        assert 'Rename/delete are unavailable' in tools[name]['description']
    assert 'Historical research-build' in tools['plugin_tool']['description']
    assert 'Current paper-studio' in tools['plugin_tool']['description']
    assert 'all build starts disabled' not in tools['plugin_tool']['description']
    manifest = ext.forward(call('tool_manifest', {'tool_name': 'paper_edit_files'}))[0]['result']['structuredContent']
    assert manifest['tool']['description'] == tools['paper_edit_files']['description']
    assert manifest['tool']['inputSchema'] == original['inputSchema']
    assert bridge.BY_NAME['paper_edit_files'] == original and legacy_tools[0]['description'].startswith('Four current')


def test_native_manifest_presentation_updates_structured_and_text_copies(extension):
    ext, _, _ = extension
    ext.gateway.current_cfg['writable_roots'] = ['figures/candidates', 'reviews']
    payload = {'success': True, 'output': {'tool': {'name': 'edit_project_files',
        'description': 'Four files and reviews only', 'inputSchema': {'properties': {'name': {'type': 'string'}}}}}}
    ext.legacy_forward = lambda message: [{'jsonrpc': '2.0', 'id': message['id'], 'result': {
        'structuredContent': deepcopy(payload), 'content': [{'type': 'text', 'text': json.dumps(payload)}], 'isError': False}}]
    result = ext.forward(call('tool_manifest', {'tool_name': 'edit_project_files'}))[0]['result']
    tool = result['structuredContent']['output']['tool']
    assert 'figures/candidates' in tool['description'] and 'Create/edit only' in tool['description']
    assert json.loads(result['content'][0]['text']) == result['structuredContent']
    assert payload['output']['tool']['description'] == 'Four files and reviews only'


@pytest.mark.parametrize('wrapped', [False, True])
def test_historical_provider_catalog_only_presents_admitted_read_tools(extension, wrapped):
    ext, _, _ = extension
    payload = {'success': True, 'output': {'plugin': 'research-build', 'toolCount': 3,
        'tools': [{'name': 'build_start'}, {'name': 'build_targets'}, {'name': 'build_status'}]}}
    ext.legacy_forward = lambda message: [{'jsonrpc': '2.0', 'id': message['id'], 'result': {
        'structuredContent': deepcopy(payload), 'content': [{'type': 'text', 'text': json.dumps(payload)}]}}]
    args = {'action': 'list', 'runner': 'runner', 'plugin': 'research-build'}
    request = call('call_runtime_tool', {'tool': 'plugin_tool', 'arguments': args}) if wrapped else call('plugin_tool', args)
    result = ext.forward(request)[0]['result']
    actual = result['structuredContent']['output']
    assert [tool['name'] for tool in actual['tools']] == ['build_targets', 'build_status']
    assert actual['toolCount'] == 2 and len(payload['output']['tools']) == 3
    assert json.loads(result['content'][0]['text']) == result['structuredContent']


def test_modern_discovery_presents_actual_candidate_scopes(extension):
    ext, _, _ = extension
    ext.gateway.current_cfg['writable_roots'] = ['manuscript/current.tex', 'reviews', 'figures/candidates']
    result = ext.forward(modern({'jsonrpc': '2.0', 'id': 1, 'method': 'server/discover'}))[0]['result']
    assert 'figures/candidates' in result['instructions']
    assert 'Round3 build_start remains disabled' in result['instructions']


def test_if_adapter_preserves_legacy_recipes_and_exact_writer_boundary(extension):
    ext,calls,_=extension
    del ext.base.policy
    ext.gateway.current_cfg.update(legacy_provider_only=True, writable_roots=['drafts'], admitted_tools=['paper_read_files'])
    ext.base.ROOT='/isolated/PaperWriting';ext.base.WRITER=CFG['native_project'];ext.base.RUNNER='runner';ext.base.PREFIXES={'drafts'}
    result=ext.forward(call('paper_read_files',{'project_id':'paper'}))
    assert not result[0]['result']['isError']
    assert error_code(ext.forward(call('paper_tex_build_submit',{'project_id':'paper'})))=='PERMISSION_DENIED'
    assert 'fixed recipes' in ext.instructions(ext.config())
    ext.base.ROOT='/foreign'
    assert error_code(ext.forward(call('paper_read_files',{'project_id':'paper'})))=='CONFIG_INVALID'
