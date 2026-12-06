"""Project-writable candidate declarations inherit an existing trusted recipe."""

import json
import re

from paper_studio.security.policy import encoded, fail, path_for, relpath, safe_read, sha


SCHEMA = 'paper-studio.candidate.v1'
ROOT = 'reviews/webcodex'
SUFFIX = '.candidate.json'
FIELDS = {'schema', 'project_id', 'tex_path', 'base_target', 'source_sha256',
          'base_recipe_sha256'}
MAX_DECLARATION_BYTES = 64 * 1024


def recipe_sha256(target):
    return sha(encoded(target))


def _unique_fields(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('Duplicate candidate declaration field')
        value[key] = item
    return value


def trusted_target(cfg, tex_path):
    """Return a target only for a declared, currently writable candidate source."""
    if not isinstance(tex_path, str):
        return None
    relative = relpath(tex_path)
    if not relative.is_relative_to(ROOT) or relative.suffix != '.tex':
        return None
    if tex_path.endswith('.review.tex'):
        return None
    targets = cfg.get('execution_policy', {}).get('tex_targets', {})
    if any(target['tex_path'] == tex_path for target in targets.values()):
        return None
    declaration_path = tex_path + SUFFIX
    declaration = path_for(cfg, declaration_path, write=True)
    if not declaration.exists():
        fail('BUILD_TARGET_DENIED',
             'Candidate requires an adjacent declaration; call paper_capabilities for registration fields and trusted recipe hashes',
             declaration_path=declaration_path, discover={'tool': 'paper_capabilities'})
    path_for(cfg, tex_path, write=True)
    raw = safe_read(cfg['project_root'], declaration_path, MAX_DECLARATION_BYTES)
    try:
        value = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, UnicodeError, RecursionError):
        fail('CANDIDATE_INVALID', 'Candidate declaration must be bounded JSON with unique fields')
    if not isinstance(value, dict) or set(value) != FIELDS or value.get('schema') != SCHEMA:
        fail('CANDIDATE_INVALID', 'Candidate declaration requires the exact candidate schema fields')
    if value['project_id'] != cfg['project_id']:
        fail('PROJECT_DENIED', 'Candidate declaration belongs to another project')
    relpath(value['tex_path'])
    if value['tex_path'] != tex_path:
        fail('CANDIDATE_INVALID', 'Candidate declaration must identify its adjacent TeX source')
    for field in ('source_sha256', 'base_recipe_sha256'):
        if not isinstance(value[field], str) or not re.fullmatch('[0-9a-f]{64}', value[field]):
            fail('CANDIDATE_INVALID', 'Candidate source and recipe require lowercase SHA256 values')
    base_name = value['base_target']
    if not isinstance(base_name, str) or base_name not in targets:
        fail('BUILD_TARGET_DENIED', 'Candidate base_target must select this project\'s static trusted target')
    base = targets[base_name]
    if recipe_sha256(base) != value['base_recipe_sha256']:
        fail('REVISION_CONFLICT', 'Candidate base recipe differs from its declared SHA256')
    source = safe_read(cfg['project_root'], tex_path, 4 * 1024**2)
    if sha(source) != value['source_sha256']:
        fail('REVISION_CONFLICT', 'Candidate source differs from its declared SHA256')
    binding = {
        'schema': SCHEMA,
        'tex_path': tex_path,
        'declaration_path': declaration_path,
        'declaration_sha256': sha(raw),
        'declaration_bytes': len(raw),
        'base_target': base_name,
        'base_recipe_sha256': value['base_recipe_sha256'],
        'source_sha256': value['source_sha256'],
    }
    language = base.get('language')
    if language is None and base_name in {'en', 'zh'}:
        language = base_name
    if language in {'en', 'zh'}:
        binding['language'] = language
    target = {**base, 'tex_path': tex_path, '_candidate_binding': binding}
    return 'candidate-' + sha(tex_path.encode())[:24], target


def declaration_input(cfg, binding):
    """Bind the exact declaration bytes read during target selection."""
    path_for(cfg, binding['tex_path'], write=True)
    path_for(cfg, binding['declaration_path'], write=True)
    raw = safe_read(cfg['project_root'], binding['declaration_path'], MAX_DECLARATION_BYTES)
    if sha(raw) != binding['declaration_sha256'] or len(raw) != binding['declaration_bytes']:
        fail('REVISION_CONFLICT', 'Candidate declaration changed during dependency planning')
    return {'path': binding['declaration_path'], 'bytes': len(raw), 'sha256': sha(raw)}
