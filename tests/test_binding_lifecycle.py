"""Binding fences also cover Native compatibility wrappers and provider calls."""
import pytest

from paper_studio.binding.lifecycle import SCHEMA
from paper_studio.security.policy import StudioError
from test_extension_bridge import extension, call, observe, error_code


def managed(extension, state='bound'):
    ext, calls, _ = extension
    ext.gateway.current_cfg.update(_config_revision='a' * 64, binding_lifecycle={
        'schema': SCHEMA, 'state': state, 'generation': 'b' * 64})

    def locked_gateway_call(name, arguments):
        ext.gateway.calls.append({'tool': name, 'arguments': arguments})
        return {'accepted': True, 'build_id': 'rb_synthetic'}

    ext.gateway.call = locked_gateway_call
    return ext, calls


@pytest.mark.parametrize('name,args', [
    ('edit_project_files', {'changes': [{'kind': 'create', 'path': 'reviews/a'}]}),
    ('read_files', {'items': [{'path': 'manuscript/private.tex'}]}),
    ('plugin_tool', {'action': 'describe', 'runner': 'runner',
                     'plugin': 'research-build', 'tool': 'build_start'}),
    ('call_runtime_tool', {'tool': 'edit_project_files', 'arguments': {'changes': []}}),
])
def test_managed_connection_cannot_fall_back_to_generic_native_routes(extension, name, args):
    ext, calls = managed(extension)
    assert error_code(ext.forward(call(name, args))) == 'TOOL_DENIED'
    assert not calls and not ext.gateway.native


def test_opaque_provider_call_requires_current_binding_revision(extension):
    ext, calls = managed(extension)
    binding = observe(ext)
    arguments = {'project_id': 'paper', 'request_id': 'build'}
    request = {'action': 'call', 'binding': binding, 'arguments': arguments}
    assert error_code(ext.forward(call('plugin_tool', request))) == 'BINDING_REVISION_REQUIRED'
    arguments['expected_config_revision'] = '0' * 64
    assert error_code(ext.forward(call('plugin_tool', request))) == 'CONFIG_CHANGED'
    arguments['expected_config_revision'] = 'a' * 64
    reply = ext.forward(call('plugin_tool', request))
    assert reply[0]['result']['structuredContent']['accepted']
    assert ext.gateway.calls[-1]['tool'] == 'paper_tex_build_submit'
    assert ext.gateway.calls[-1]['arguments']['expected_config_revision'] == 'a' * 64
    assert len(ext.gateway.native) == 1  # describe only; call uses the locked facade
    assert not calls


def test_unbound_connection_blocks_opaque_and_wrapped_file_reads(extension):
    ext, calls = managed(extension)
    binding = observe(ext)
    ext.gateway.current_cfg['binding_lifecycle']['state'] = 'unbound'
    assert error_code(ext.forward(call('plugin_tool', {
        'action': 'call', 'binding': binding,
        'arguments': {'project_id': 'paper', 'expected_config_revision': 'a' * 64},
    }))) == 'PROJECT_UNBOUND'
    assert error_code(ext.forward(call('call_runtime_tool', {
        'tool': 'paper_read_files', 'arguments': {
            'project_id': 'paper', 'items': [{'path': 'manuscript/main.tex'}]},
    }))) == 'PROJECT_UNBOUND'
    assert not calls and len(ext.gateway.native) == 1


def test_managed_connection_refuses_legacy_resource_link(extension):
    ext, calls = managed(extension)
    result = ext.forward({'jsonrpc': '2.0', 'id': 3, 'method': 'resources/read',
                          'params': {'uri': 'native://legacy-issued'}})
    assert result[0]['error']['code'] == -32603
    assert not calls


@pytest.mark.parametrize('state,revision,code', [
    ('bound', None, 'BINDING_REVISION_REQUIRED'),
    ('bound', '0' * 64, 'CONFIG_CHANGED'),
    ('unbound', 'a' * 64, 'PROJECT_UNBOUND'),
])
def test_provider_direct_dispatch_cannot_bypass_gateway_fence(state, revision, code):
    from paper_studio.provider.main import dispatch
    cfg = {'project_id': 'paper', '_config_revision': 'a' * 64, 'binding_lifecycle': {
        'schema': SCHEMA, 'state': state, 'generation': 'b' * 64}}
    args = {'project_id': 'paper', 'request_id': 'build', 'tex_path': 'manuscript/main.tex',
            'expected_revision': 'f' * 64}
    if revision:
        args['expected_config_revision'] = revision
    with pytest.raises(StudioError) as error:
        dispatch(cfg, 'paper_tex_build_submit', args)
    assert error.value.code == code
