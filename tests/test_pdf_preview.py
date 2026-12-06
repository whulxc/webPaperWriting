"""The opt-in panel is current-binding only and cannot override project guards."""
from copy import deepcopy
import json

import pytest

from test_archive_delivery import archived
from paper_studio.contracts import BY_NAME
from paper_studio.gateway import preview
from paper_studio.gateway.main import Gateway
from paper_studio.gateway.extension_bridge import ExtensionBridge
from paper_studio.gateway.protocol import dispatch, MODERN_VERSION, VERSION_KEY, CAPABILITIES_KEY
from paper_studio.security.policy import StudioError, sha


@pytest.fixture
def panel(archived):
    cfg, builds = archived
    cfg.pop('admission_profile')
    cfg.update(native_project='agent:fixture:paperwriting', client_id='fixture-runner', instance_id='fixture-fourth',
               admitted_tools=['paper_pdf_preview', 'paper_build_artifact'],
               pdf_preview={'version': 'shortpaper-r02', 'build_ids': builds})
    gateway = object.__new__(Gateway)
    gateway.cfg = lambda: cfg
    gateway.resources = {}
    gateway.client = lambda *a, **k: pytest.fail('The panel must not call Native or open stdio')
    return cfg, builds, gateway


def test_preview_config_is_explicit_and_cannot_select_a_project():
    preview.validate_config({})
    for value in [False, {}, {'project_id': 'foreign'},
                  {'version': '../other', 'build_ids': {'en': 'rb_' + '1'*24, 'zh': 'rb_'+'2'*24}},
                  {'version': 'ok', 'build_ids': {'en': 'rb_'+'1'*24, 'zh': 'rb_'+'1'*24}}]:
        with pytest.raises(StudioError) as error:
            preview.validate_config({'pdf_preview': value})
        assert error.value.code == 'CONFIG_INVALID'


def test_preview_resource_load_uses_utf8_independently_of_host_locale(monkeypatch):
    from pathlib import Path
    original = Path.read_text

    def read(path, encoding=None, **kwargs):
        return original(path, encoding=encoding or 'cp1252', **kwargs)

    monkeypatch.setattr(Path, 'read_text', read)
    assert preview._html() == preview._HTML


def test_opt_in_adds_thread_only_and_resource_fits_protocol_budget(panel):
    cfg, _, _ = panel
    descriptor = preview.present_tool(BY_NAME[preview.TOOL], cfg)
    assert descriptor['title'] == '备用 PDF 预览'
    assert 'fallback' in descriptor['description']
    assert descriptor['_meta']['openai/ui']['entrypoints'] == [{'type': 'thread'}]
    assert descriptor['_meta']['ui']['resourceUri'] == descriptor['_meta']['openai/outputTemplate'] == preview.UI_URI
    value = preview.read_ui(cfg)
    assert len(json.dumps(value).encode()) < 3 * 1024**2 - 4096
    content = value['contents'][0]
    assert preview.UI_URI.endswith(sha(content['text'].encode()) + '.html')
    assert '@@PDFJS_' not in content['text']
    assert 'Adobe-GB1-UCS2.bcmap' in content['text']
    assert content['_meta']['ui']['csp'] == {'connectDomains': [], 'resourceDomains': []}
    disabled = {k: v for k, v in cfg.items() if k != 'pdf_preview'}
    assert '_meta' not in preview.present_tool(BY_NAME[preview.TOOL], disabled)
    assert preview.ui_resources(disabled) == []
    with pytest.raises(StudioError):
        preview.read_ui(disabled)


@pytest.mark.parametrize('modern', [False, True])
@pytest.mark.parametrize('extended', [False, True])
def test_thread_empty_arguments_use_exact_current_archive(panel, modern, extended):
    cfg, builds, gateway = panel
    instance = gateway
    if extended:
        instance = object.__new__(ExtensionBridge)
        instance.gateway = gateway
        instance.config = lambda: cfg
        instance.legacy_result = lambda message: {'tools': [], 'resources': []}
    def call(method, params):
        if modern:
            params = {**params, '_meta': {VERSION_KEY: MODERN_VERSION, CAPABILITIES_KEY: {}}}
        return dispatch(instance, {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})['result']
    descriptors = {t['name']: t for t in call('tools/list', {})['tools']}
    assert descriptors[preview.TOOL]['_meta']['openai/ui']['entrypoints'] == [{'type': 'thread'}]
    assert call('resources/read', {'uri': preview.UI_URI})['contents'][0]['text'] == preview.read_ui(cfg)['contents'][0]['text']
    result = call('tools/call', {'name': preview.TOOL, 'arguments': {}})
    assert not result['isError']
    data = result['structuredContent']
    assert data['preview_context']['native_project'] == cfg['native_project']
    assert data['files']['en']['build_id'] == builds['en']
    assert data['config_revision'] == cfg['_config_revision']
    assert data['source_type'] == 'immutable_version_archive'
    for arguments in ({'project_id': 'foreign'}, {'project_id': cfg['project_id']}, {'version': 'other'}):
        rejected = call('tools/call', {'name': preview.TOOL, 'arguments': arguments})
        assert rejected['isError']
    # Existing tools still require their original project identity.
    assert call('tools/call', {'name': 'paper_build_artifact', 'arguments': {
        'project_id': 'foreign', 'build_id': builds['en'], 'path': 'main_en.pdf', 'action': 'chunk'}})['isError']


def test_managed_archive_accepts_matching_project_and_binding_revision(panel):
    cfg, builds, gateway = panel
    cfg['binding_lifecycle'] = {'schema': 'paper-studio.binding-lifecycle.v1',
                                'state': 'bound', 'generation': 'd'*64}
    args = {'project_id': cfg['project_id'], 'expected_config_revision': cfg['_config_revision']}
    result = gateway.call(preview.TOOL, args)
    assert result['source_type'] == 'immutable_version_archive'
    assert result['files']['en']['build_id'] == builds['en']
    assert result['preview_request'] == args
    for change, code in [({'project_id': 'another'}, 'PROJECT_DENIED'),
                         ({'expected_config_revision': 'e'*64}, 'CONFIG_CHANGED')]:
        with pytest.raises(StudioError) as error:
            gateway.call(preview.TOOL, {**args, **change})
        assert error.value.code == code


def test_unconfigured_binding_and_mutated_archive_fail_closed(panel):
    cfg, builds, _ = panel
    disabled = deepcopy(cfg); disabled.pop('pdf_preview')
    with pytest.raises(StudioError, match='no explicitly selected'):
        preview.describe_current(disabled)
    swapped = deepcopy(cfg); swapped['pdf_preview']['build_ids'] = {'en': builds['zh'], 'zh': builds['en']}
    with pytest.raises(StudioError, match='language'):
        preview.describe_current(swapped)


def completed_request(cfg, builds, languages=('en',)):
    from paper_studio.provider import jobs
    return {'project_id': cfg['project_id'], 'expected_config_revision': cfg['_config_revision'],
            'version': 'author-review-r03', 'build_ids': {lang: builds[lang] for lang in languages},
            'expected_sha256': {lang: jobs.read_status(cfg, builds[lang])['result']['pdf_sha256']
                                for lang in languages}}


@pytest.mark.parametrize('languages', [('en',), ('zh',), ('en', 'zh')])
def test_completed_build_preview_pins_the_exact_tool_selection(panel, languages):
    cfg, builds, gateway = panel
    cfg['pdf_preview'] = {'allow_completed_builds': True}
    preview.validate_config(cfg)
    args = completed_request(cfg, builds, languages)
    value = gateway.call(preview.TOOL, args)
    assert set(value['files']) == set(languages)
    assert value['source_type'] == 'completed_build'
    assert value['preview_request'] == args
    assert value['delivery_status'] == 'preview_ready'
    assert value['user_opened'] is False
    assert value['chatgpt_bytes_received'] is False
    assert cfg['pdf_preview'] == {'allow_completed_builds': True}
    assert preview.describe_current(cfg, args) == value
    with pytest.raises(StudioError, match='Select this completed build'):
        gateway.call(preview.TOOL, {})


@pytest.mark.parametrize('change,code', [
    ({'expected_config_revision': 'f'*64}, 'CONFIG_CHANGED'),
    ({'project_id': 'other-project'}, 'PROJECT_DENIED'),
    ({'expected_sha256': {'en': '0'*64}}, 'ARTIFACT_CHANGED'),
    ({'build_ids': {'zh': 'rb_'+'1'*24}, 'expected_sha256': {'zh': '0'*64}}, 'LANGUAGE_IDENTITY_CONFLICT'),
    ({'version': '../foreign'}, 'INVALID_ARGUMENT'),
    ({'path': '/tmp/other.pdf'}, 'INVALID_ARGUMENT'),
])
def test_completed_build_preview_rejects_untrusted_selection(panel, change, code):
    cfg, builds, _ = panel
    cfg['pdf_preview'] = {'allow_completed_builds': True}
    args = {**completed_request(cfg, builds), **change}
    with pytest.raises(StudioError) as error:
        preview.describe_current(cfg, args)
    assert error.value.code == code


def test_preview_failure_and_drive_policy_never_produce_a_card(panel):
    from pathlib import Path
    from paper_studio.security.policy import atomic_json
    cfg, builds, gateway = panel
    cfg['pdf_preview'] = {'allow_completed_builds': True}
    args = completed_request(cfg, builds)
    status_path = Path(cfg['artifact_root']) / builds['en'] / 'status.json'
    status = json.loads(status_path.read_text())
    status['status'] = 'failed'
    atomic_json(status_path, status)
    with pytest.raises(StudioError) as error:
        gateway.call(preview.TOOL, args)
    assert error.value.code == 'BUILD_NOT_COMPLETE'
    cfg['chat_file_delivery'] = 'drive_links_only'
    assert not preview.ui_resources(cfg)
    assert '_meta' not in preview.present_tool(BY_NAME[preview.TOOL], cfg)
    with pytest.raises(StudioError) as error:
        gateway.call(preview.TOOL, args)
    assert error.value.code == 'CHAT_FILE_DELIVERY_DISABLED'


def test_completed_build_changed_bytes_and_snapshot_are_rejected(panel):
    from pathlib import Path
    cfg, builds, _ = panel
    cfg['pdf_preview'] = {'allow_completed_builds': True}
    args = completed_request(cfg, builds)
    job = Path(cfg['artifact_root']) / builds['en']
    pdf = job / 'output/main_en.pdf'
    original = pdf.read_bytes()
    pdf.write_bytes(original + b'changed')
    with pytest.raises(StudioError) as error:
        preview.describe_current(cfg, args)
    assert error.value.code in {'ARTIFACT_TAMPERED', 'BUILD_PROOF_INVALID'}
    pdf.write_bytes(original)
    (job / 'source/manuscripts/shortpaper/r02/main_en.tex').write_text('changed source')
    with pytest.raises(StudioError) as error:
        preview.describe_current(cfg, args)
    assert error.value.code == 'SNAPSHOT_TAMPERED'


def test_managed_preview_blocks_stale_selection_and_unbound_runtime_is_local(panel):
    cfg, builds, gateway = panel
    cfg['pdf_preview'] = {'allow_completed_builds': True}
    cfg['binding_lifecycle'] = {'schema': 'paper-studio.binding-lifecycle.v1',
                                'state': 'bound', 'generation': 'd'*64}
    args = completed_request(cfg, builds)
    assert gateway.call(preview.TOOL, args)['files']['en']['build_id'] == builds['en']
    with pytest.raises(StudioError) as error:
        gateway.call(preview.TOOL, {})
    assert error.value.code == 'BINDING_REVISION_REQUIRED'
    stale = deepcopy(args)
    cfg['_config_revision'] = 'e'*64
    with pytest.raises(StudioError) as error:
        gateway.call(preview.TOOL, stale)
    assert error.value.code == 'CONFIG_CHANGED'
    cfg['binding_lifecycle']['state'] = 'unbound'
    with pytest.raises(StudioError) as error:
        gateway.call(preview.TOOL, completed_request(cfg, builds))
    assert error.value.code == 'PROJECT_UNBOUND'
    runtime = gateway.call('paper_runtime_status', {})
    assert runtime['binding']['state'] == 'unbound'
    assert runtime['binding']['project_id'] is None
    assert runtime['authorized_projects'] == []

