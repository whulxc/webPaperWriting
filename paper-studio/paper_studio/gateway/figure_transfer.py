"""Admit modern and cached clients to the same bound artifact transport."""
from paper_studio.capabilities import (ARTIFACT_TRANSFER, DESKTOP_TOOL, require_admitted,
                                       require_edit_kind, tool_capability)
from paper_studio.contracts import BY_NAME, validate
from paper_studio.security.policy import fail


def transfer(cfg, tool_name, args):
    require_admitted(cfg, ARTIFACT_TRANSFER)
    require_admitted(cfg, DESKTOP_TOOL)
    if tool_name == 'paper_pptx_edit':
        require_admitted(cfg, tool_name)
        if (args.get('action') != 'export' or set(args) != {'project_id','action','request_id','program'}
                or set(args['program']) != {'desktop_transfer'}):
            fail('SCHEMA_INVALID', 'Use the desktop_transfer program alone with action=export and request_id')
        request = args['program']['desktop_transfer']
        if not isinstance(request,dict) or {'project_id','expected_config_revision'}.intersection(request):
            fail('SCHEMA_INVALID','Transfer arguments inherit the authenticated project binding')
        validate({**request,'project_id':cfg['project_id']}, BY_NAME[ARTIFACT_TRANSFER]['inputSchema'])
    else:
        request = {k:v for k,v in args.items() if k!='project_id'}
    availability = tool_capability(cfg, ARTIFACT_TRANSFER, request)
    if availability['status'] != 'available':
        error = 'PERMISSION_DENIED' if availability['status']=='permission_denied' else 'DESKTOP_DELIVERY_NOT_CONFIGURED'
        fail(error, availability['reason'])
    if request['action'] == 'import':
        require_admitted(cfg,'paper_edit_files')
        require_edit_kind(cfg,'create')
    elif request['action'] == 'export':
        require_admitted(cfg,'paper_build_artifact')
    from paper_studio.drive.artifact_transfer import dispatch
    return dispatch(cfg, request)
