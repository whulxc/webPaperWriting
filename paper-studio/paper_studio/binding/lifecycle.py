"""Opt-in connection binding generations and server-side request fences.

The connection config carries the generation, so rebinding the same paper again
cannot restore a former configuration revision. Fixed legacy connections keep
their existing contract until explicitly activated by paper-project.
"""
from __future__ import annotations

from copy import deepcopy
import re

from paper_studio.security.policy import encoded, fail, sha

SCHEMA = 'paper-studio.binding-lifecycle.v1'
FIELD = 'binding_lifecycle'
DISCOVERY = frozenset({
    'paper_runtime_status', 'paper_capabilities', 'paper_project_context',
    'paper_project_inventory', 'paper_read_files',
})


def validate(cfg):
    value = cfg.get(FIELD)
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) != {'schema', 'state', 'generation'}
            or value.get('schema') != SCHEMA
            or value.get('state') not in {'bound', 'unbound'}
            or not isinstance(value.get('generation'), str)
            or not re.fullmatch(r'[0-9a-f]{64}', value['generation'])):
        fail('BINDING_STATE_INVALID', 'Connection binding state is invalid')
    if cfg.get('projects') or cfg.get('_projects'):
        fail('BINDING_MULTI_PROJECT', 'Managed lifecycle requires one paper per connection')
    return value


def describe_binding(cfg):
    value = validate(cfg)
    return {
        'managed': value is not None,
        'state': value['state'] if value else 'legacy_fixed',
        'generation': value['generation'] if value else None,
        'config_revision': cfg.get('_config_revision'),
        'project_id': cfg['project_id'] if not value or value['state'] == 'bound' else None,
        'requires_config_revision': value is not None,
    }


def guard_request(cfg, name, args):
    """Fence all non-discovery calls, including read-only file delivery."""
    value = validate(cfg)
    if value is None or name == 'paper_runtime_status':
        return
    if value['state'] != 'bound':
        fail('PROJECT_UNBOUND', 'Connection is unbound; use paper-project bind before accessing a paper')
    if name in DISCOVERY:
        # Reads remain useful to obtain the latest revision. A supplied stale
        # revision is rejected even on a discovery request.
        expected = args.get('expected_config_revision')
        if expected is None:
            return
    else:
        expected = args.get('expected_config_revision')
        if expected is None:
            fail('BINDING_REVISION_REQUIRED', 'Read current project context and include expected_config_revision')
    if expected != cfg.get('_config_revision'):
        fail('CONFIG_CHANGED', 'Connection binding changed; refresh the selected project context')


def transition(cfg, state, operation_id):
    if state not in {'bound', 'unbound'}:
        fail('INVALID_ARGUMENT', 'Expected bound or unbound connection state')
    if (not isinstance(operation_id, str)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', operation_id)):
        fail('INVALID_ARGUMENT', 'A bounded operation ID is required')
    previous = validate(cfg)
    candidate = {key: deepcopy(value) for key, value in cfg.items() if not key.startswith('_')}
    generation = sha(encoded({
        'previous': previous,
        'previous_revision': cfg.get('_config_revision'),
        'operation_id': operation_id,
        'state': state,
        'project_id': cfg['project_id'],
        'project_root': cfg['project_root'],
    }))
    candidate[FIELD] = {'schema': SCHEMA, 'state': state, 'generation': generation}
    validate(candidate)
    return candidate


def rebind_generation(old, candidate, operation_id):
    """Deterministic candidate bytes for the existing reviewed transaction."""
    if validate(old) is None:
        return candidate
    value = dict(candidate)
    value['_config_revision'] = old.get('_config_revision') or sha(encoded(old))
    return transition(value, 'bound', operation_id)
