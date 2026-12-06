from unittest.mock import patch
import pytest
from paper_studio.capabilities import describe_capabilities, tool_capability, admitted_tool_names
from paper_studio.gateway.figure_transfer import transfer
from paper_studio.contracts import BY_NAME, validate
from paper_studio.security.policy import StudioError

def binding():
    return {'project_id':'fixture','project_root':'/project','writable_roots':['figures/candidates'],
            'readonly_roots':['materials'],'execution_policy':{'figure_root':'figures/candidates'},
            'drive_desktop':{'project_folder_id':'project-id','project_folder':'Project'},'admission_profile':'paper-editor.v4'}

def old(args):
    return {'project_id':'fixture','request_id':'client1','action':'export','program':{'desktop_transfer':args}}

def test_both_schemas_use_one_transfer_service():
    cfg=binding()
    request={'path':'v1/source.pptx','file_id':'file-id','expected_sha256':'1'*64,'action':'import',
             'destination':'figures/candidates/v1/source.pptx'}
    named={'project_id':'fixture',**request}
    validate(named,BY_NAME['paper_artifact_transfer']['inputSchema'])
    validate(old(request),BY_NAME['paper_pptx_edit']['inputSchema'])
    with patch('paper_studio.drive.artifact_transfer.dispatch',return_value={'ok':True}) as actual:
        for tool,args in [('paper_artifact_transfer',named),('paper_pptx_edit',old(request))]:
            assert transfer(cfg,tool,args)=={'ok':True}
            actual.assert_called_with(cfg,request)

def test_cached_schema_cannot_change_binding_or_mix_an_edit():
    req={'action':'import','path':'a','expected_sha256':'2'*64,'file_id':'one','destination':'figures/candidates/a'}
    for args in [old({**req,'project_id':'second'}),{**old(req),'commands':[]},{**old(req),'action':'edit'}]:
        with pytest.raises(StudioError):transfer(binding(),'paper_pptx_edit',args)

def test_missing_binding_denied_and_explicit_ceiling_preserved():
    cfg=binding(); cfg.pop('drive_desktop')
    assert tool_capability(cfg,'paper_artifact_transfer')['status']=='not_configured'
    cfg=binding(); cfg['allowed_edit_kinds']=['edit']
    assert tool_capability(cfg,'paper_artifact_transfer',{'action':'import'})['status']=='permission_denied'
    cfg=binding(); cfg['admitted_tools']=['paper_pptx_edit','paper_artifact_transfer']
    assert tool_capability(cfg,'paper_artifact_transfer')['status']=='permission_denied'
    with pytest.raises(StudioError):transfer(cfg,'paper_pptx_edit',old({'action':'inspect','path':'p','expected_sha256':'f'*64}))
    cfg=binding();cfg['allowed_edit_kinds']=['create']
    assert tool_capability(cfg,'paper_pptx_edit')['actions']['editable_math_rich_text']['status']=='permission_denied'

def test_new_project_profile_inherits_only_intended_extra_routes():
    cfg=binding();cfg['admission_profile']='paper-editor.figures.v1'
    assert 'paper_artifact_transfer' in admitted_tool_names(cfg)
    assert 'paper_index_revise' not in admitted_tool_names(cfg)
    del cfg['drive_desktop']
    assert tool_capability(cfg,'paper_artifact_transfer')['status']=='not_configured'
