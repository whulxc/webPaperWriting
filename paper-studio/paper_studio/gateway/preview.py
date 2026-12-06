"""Opt-in current-binding manuscript viewer; never a global PDF file handler."""
from copy import deepcopy
import json
from pathlib import Path
import re

from paper_studio.gateway.download import describe_archive, UI_MIME
from paper_studio.security.policy import encoded, fail, sha

TOOL = 'paper_pdf_preview'
_ROOT = Path(__file__).parent


def validate_config(cfg):
    value = cfg.get('pdf_preview')
    if value is None:
        return
    if isinstance(value, dict) and value == {'allow_completed_builds': True}:
        return
    if (not isinstance(value, dict) or set(value) - {'version', 'build_ids', 'allow_completed_builds'}
            or ('allow_completed_builds' in value and type(value['allow_completed_builds']) is not bool)
            or not {'version', 'build_ids'} <= set(value)
            or not isinstance(value['version'], str)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', value['version'])
            or not isinstance(value['build_ids'], dict)
            or set(value['build_ids']) != {'en', 'zh'}
            or any(not isinstance(bid, str) or not re.fullmatch(r'rb_[a-f0-9]{24}', bid)
                   for bid in value['build_ids'].values())
            or value['build_ids']['en'] == value['build_ids']['zh']):
        fail('CONFIG_INVALID', 'pdf_preview requires a bilingual archive or allow_completed_builds=true')


def _html():
    manifest = json.loads((_ROOT / 'preview_vendor/SOURCE.json').read_text(encoding='utf-8'))
    parts = {}
    for name in ('pdf.worker.min.mjs', 'pdf.min.mjs'):
        raw = (_ROOT / 'preview_vendor' / name).read_bytes()
        if sha(raw) != manifest['files'][name]:
            fail('RESOURCE_INTEGRITY', 'Bundled PDF renderer differs from its pinned source')
        parts[name] = raw.decode().replace('</script', '<\\/script')
    cmaps = (_ROOT / 'preview_vendor/cmaps.json').read_bytes()
    if sha(cmaps) != manifest['files']['cmaps.json']:
        fail('RESOURCE_INTEGRITY', 'Bundled PDF CMaps differ from their pinned source')
    return (_ROOT / 'pdf-preview.html').read_text(encoding='utf-8').replace(
        '@@PDFJS_WORKER@@', parts['pdf.worker.min.mjs']).replace(
        '@@PDFJS_MAIN@@', parts['pdf.min.mjs']).replace('@@PDFJS_CMAPS@@', cmaps.decode())


# A resource URI is a cache key. Its bytes stay fixed for this loaded runtime.
_HTML = _html()
UI_URI = f'ui://paper-studio/pdf-preview-v1-{sha(_HTML.encode())}.html'


def enabled(cfg):
    from paper_studio.capabilities import admitted_tool_names
    from paper_studio.gateway.delivery_policy import restricted
    return not restricted(cfg) and bool(cfg.get('pdf_preview')) and {TOOL, 'paper_build_artifact'} <= admitted_tool_names(cfg)


def present_tool(tool, cfg):
    from paper_studio.gateway.delivery_policy import restricted
    if restricted(cfg):
        value = deepcopy(tool)
        value.pop('_meta', None)
        if tool.get('name') in {'paper_build_artifact', 'project_artifact', 'paper_section_delivery', TOOL}:
            value['description'] = value.get('description', '') + ' This connection uses chat_file_delivery=drive_links_only. Return text and metadata or existing Drive links. File export to Chat, image/chunk replies and delivery widgets are disabled.'
        return value
    if tool.get('name') == 'paper_section_delivery':
        from paper_studio.gateway.download import UI_URI as DOWNLOAD_URI, ui_resources as download_resources
        if any(resource['uri'] == DOWNLOAD_URI for resource in download_resources(cfg)):
            return tool
        value = deepcopy(tool)
        metadata = value.get('_meta', {})
        for key in ('ui', 'openai/outputTemplate', 'openai/ui', 'openai/widgetAccessible'):
            metadata.pop(key, None)
        if not metadata:
            value.pop('_meta', None)
        return value
    if tool.get('name') != TOOL:
        return tool
    value = deepcopy(tool)
    value.pop('_meta', None)
    if enabled(cfg):
        value['_meta'] = {'ui': {'resourceUri': UI_URI, 'visibility': ['model', 'app']},
                          'openai/outputTemplate': UI_URI,
                          'openai/ui': {'entrypoints': [{'type': 'thread'}]},
                          'openai/widgetAccessible': True}
    return value


def ui_resources(cfg):
    if not enabled(cfg):
        return []
    return [{'uri': UI_URI, 'mimeType': UI_MIME, 'name': 'Fallback project PDF viewer'}]


def read_ui(cfg):
    if not enabled(cfg):
        fail('RESOURCE_NOT_FOUND', 'This project has not enabled the PDF preview panel')
    return {'contents': [{'uri': UI_URI, 'mimeType': UI_MIME, 'text': _HTML,
        '_meta': {'ui': {'csp': {'connectDomains': [], 'resourceDomains': []}},
                  'openai/ui': {'availableDisplayModes': ['inline', 'fullscreen']}}}]}


def describe_current(cfg, args=None):
    from paper_studio.capabilities import require_admitted
    require_admitted(cfg, TOOL)
    require_admitted(cfg, 'paper_build_artifact')
    validate_config(cfg)
    args = args or {}
    if not cfg.get('pdf_preview'):
        fail('PREVIEW_NOT_CONFIGURED', 'Current binding has no explicitly selected PDF archive')
    required = ('project_id', 'native_project', 'client_id', 'instance_id', '_config_revision')
    if any(not isinstance(cfg.get(key), str) or not cfg[key] for key in required):
        fail('CONFIG_INVALID', 'PDF preview requires the current project and native binding identity')
    if args and set(args) != {'project_id', 'expected_config_revision'}:
        result = describe_completed(cfg, args)
    else:
        if args:
            from paper_studio.security.policy import project
            project(cfg, args['project_id'])
            if args['expected_config_revision'] != cfg['_config_revision']:
                fail('CONFIG_CHANGED', 'The selected project binding changed; refresh project context')
        configured = cfg['pdf_preview']
        if not {'version', 'build_ids'} <= set(configured):
            fail('PREVIEW_SELECTION_REQUIRED', 'Select this completed build with project, binding revision and PDF SHA256')
        result = describe_archive(cfg, configured)
    return {**result, 'schema': 'paper-studio.pdf-preview.v1', 'preview_context': {
        key: cfg[key] for key in required if key != '_config_revision'},
        'preview_request': args, 'delivery_status': 'preview_ready',
        'chatgpt_bytes_received': False, 'user_opened': False,
        'delivery_role': 'fallback', 'primary_review': 'google_drive_preview'}


def describe_completed(cfg, args):
    """Pin a completed build selection in the tool result, never shared config."""
    from paper_studio.drive.target_display import review_build_pdf, review_build_source
    from paper_studio.provider import jobs
    from paper_studio.security.policy import project

    if not cfg['pdf_preview'].get('allow_completed_builds'):
        fail('PREVIEW_NOT_CONFIGURED', 'This binding has not enabled completed-build preview')
    fields = {'project_id', 'expected_config_revision', 'version', 'build_ids', 'expected_sha256'}
    if set(args) != fields:
        fail('INVALID_ARGUMENT', 'Completed preview requires project, current binding, version, builds and PDF hashes')
    project(cfg, args['project_id'])
    if args['expected_config_revision'] != cfg['_config_revision']:
        fail('CONFIG_CHANGED', 'The selected project binding changed; refresh project context')
    version, selected, hashes = args['version'], args['build_ids'], args['expected_sha256']
    if (not isinstance(version, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', version)
            or not isinstance(selected, dict) or not selected or not set(selected) <= {'en', 'zh'}
            or not isinstance(hashes, dict) or set(hashes) != set(selected)
            or len(set(selected.values())) != len(selected)
            or any(not isinstance(bid, str) or not re.fullmatch(r'rb_[a-f0-9]{24}', bid)
                   for bid in selected.values())
            or any(not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest)
                   for digest in hashes.values())):
        fail('INVALID_ARGUMENT', 'Select one or two distinct EN/ZH builds and their exact PDF SHA256')
    files = {}
    for language, build_id in sorted(selected.items()):
        source = review_build_source(cfg, build_id, language)
        _, artifact = review_build_pdf(cfg, build_id)
        state = jobs.read_status(cfg, build_id)
        if artifact['sha256'] != hashes[language]:
            fail('ARTIFACT_CHANGED', 'Selected PDF SHA256 differs from the completed build')
        pages = state.get('result', {}).get('pages')
        if type(pages) is not int or not 1 <= pages <= 100 or not 0 < artifact['bytes'] <= 64 * 1024**2:
            fail('PREVIEW_LIMIT', 'Preview requires a PDF of at most 100 pages and 64 MiB')
        files[language] = {**artifact, 'build_id': build_id, 'pages': pages,
                           'filename': f'{version}-{language}.pdf', 'source_identity': source}
    return {'project_id': cfg['project_id'], 'config_revision': cfg['_config_revision'],
            'version': version, 'revision': version, 'source_type': 'completed_build',
            'scope': '本次构建 · ' + version, 'manifest_sha256': sha(encoded(files)), 'files': files}
