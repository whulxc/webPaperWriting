"""Live discovery keeps ordinary writing in Chat without granting or sending."""
from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from paper_studio.capabilities import describe_capabilities, tool_capability
from paper_studio.codex_sessions import service
from paper_studio.contracts import BY_NAME, validate
from paper_studio.gateway.main import Gateway
from paper_studio.gateway.codex_sessions import describe as describe_codex
from paper_studio.security.policy import StudioError
from paper_studio.writing_route import CHAT_WRITING_GUIDANCE, WORKFLOW_TOOLS, describe


@pytest.fixture
def cfg(tmp_path):
    (tmp_path/'draft').mkdir()
    return {'project_id':'study','project_root':str(tmp_path),'state_root':str(tmp_path/'state'),
            'artifact_root':str(tmp_path/'artifacts'),'instance_id':'fixture','client_id':'fixture',
            'native_project':'agent:fixture:paper','native_artifact_project':'agent:fixture:artifacts',
            'admission_profile':'paper-editor.project.v1','_config_revision':'a'*64,
            'admitted_tools':[name for name in WORKFLOW_TOOLS if name!='paper_copy_to_drive_desktop'] +
                             ['paper_project_context','paper_codex_threads','paper_codex_send','paper_codex_reply'],
            'writable_roots':['draft'],'readonly_roots':['materials'],'allowed_edit_kinds':['create','edit'],
            'execution_policy':{'tex_targets':{'current-en':{'tex_path':'draft/main.tex','language':'en',
                                'working_directory':'draft','tex_search_paths':[],
                                'build_profile':'pdflatex','bibliography_engine':'bibtex'}}},
            'codex_sessions':{'project_id':'study','default_thread_id':'11111111-1111-4111-8111-111111111111'}}


def gateway(cfg, monkeypatch):
    g=Gateway(None);monkeypatch.setattr(g,'cfg',lambda:cfg)
    return g


def test_full_translation_without_skill_gets_chat_writer_in_initialize_and_old_context(cfg, monkeypatch):
    g=gateway(cfg,monkeypatch);send=Mock();monkeypatch.setattr(service,'send_message',send)
    initialized=g._handle({'method':'initialize','params':{}})
    assert CHAT_WRITING_GUIDANCE in initialized['instructions']
    assert 'paper_project_context.writing_workflow' in initialized['instructions']
    # An old provider and old conversation need no installed skill or new API call.
    old={'project_id':'study','entrypoints':['HANDOFF.md'],'tool_guidance':{'existing':'preserved'}}
    monkeypatch.setattr(g,'_call_locked',lambda *args:old)
    value=g.call('paper_project_context',{'project_id':'study'})
    assert value['writing_workflow']['default_writer']=='current_chat'
    assert '整稿翻译' in value['writing_workflow']['guidance']
    assert value['tool_guidance']==old['tool_guidance'] and 'writing_workflow' not in old
    send.assert_not_called()


@pytest.mark.parametrize('legacy',[False,True])
def test_live_context_and_capability_use_the_same_current_route(cfg, monkeypatch, legacy):
    cfg['legacy_provider_only']=legacy
    g=gateway(cfg,monkeypatch);monkeypatch.setattr(g,'_call_locked',lambda *args:{'project_id':'study'})
    context=g.call('paper_project_context',{'project_id':'study'})
    capability=describe_capabilities(cfg)
    assert context['writing_workflow']==capability['writing_workflow']
    assert context['codex_sessions']['writing_route']['default_writer']=='current_chat'


def test_missing_explicit_zh_target_does_not_outsource_or_require_new_recipe(cfg):
    before=deepcopy(cfg);value=describe(cfg)
    assert value['default_writer']=='current_chat' and value['chinese_recipe']['explicit_zh_declared'] is False
    assert value['chinese_recipe']['verification']=='not_probed'
    assert '无独立zh目标不等于不能中文或必须新登记' in value['chinese_recipe']['guidance']
    assert '具体缺工具/配方/依赖项' in value['missing_item'] and cfg==before


@pytest.mark.parametrize('engine',['pdflatex','xelatex','lualatex'])
def test_chinese_registration_never_proves_font_or_engine_support(cfg,engine):
    cfg['execution_policy']['tex_targets']['current-en'].update(language='zh',build_profile=engine)
    value=describe(cfg)
    assert value['chinese_recipe']['explicit_zh_declared'] is True
    assert value['chinese_recipe']['verification']=='not_probed'
    assert '不能按引擎名判中文能力' in value['chinese_recipe']['guidance']
    row=tool_capability(cfg,'paper_build_plan')
    assert row['targets'][0]['language']=='zh'


def test_no_build_plan_permission_exposes_no_target_or_search_path(cfg):
    cfg['admitted_tools'].remove('paper_build_plan')
    cfg['execution_policy']['tex_targets']['current-en']['tex_search_paths']=['private-template-unique']
    value=describe(cfg);raw=json.dumps(value)
    assert value['chinese_recipe']['plan_status']=='permission_denied'
    assert 'explicit_zh_declared' not in value['chinese_recipe']
    assert 'draft/main.tex' not in raw and 'private-template-unique' not in raw
    assert 'current-en' not in raw and 'tex_search_paths' not in raw


def test_readonly_project_stays_readonly_and_does_not_gain_codex_workaround(cfg, monkeypatch):
    cfg['writable_roots']=[];cfg['allowed_edit_kinds']=[];before=deepcopy(cfg)
    value=describe(cfg)
    states={row['tool']:row['status'] for row in value['route']}
    assert states['paper_edit_files']=='permission_denied'
    assert '只读范围不写入、不借Codex绕权限' in value['missing_item']
    g=gateway(cfg,monkeypatch)
    with pytest.raises(StudioError):
        g.call('paper_edit_files',{'project_id':'study','changes':[{'kind':'create','path':'draft/translation.tex','content':'fixture'}]})
    assert cfg==before


def test_drive_desktop_not_admitted_does_not_become_the_delivery_route(cfg):
    value=describe(cfg);states={row['tool']:row['status'] for row in value['route']}
    assert states['paper_copy_to_drive_desktop']=='permission_denied'
    assert 'review_delivery' in value['delivery'] and '当前Chat确已连接' in value['delivery']
    assert '缺交付能力只报该缺项' in value['delivery']


def test_already_misrouted_request_uses_original_reply_without_new_send(cfg,monkeypatch):
    value=describe(cfg);existing=value['delegation']['already_sent']
    assert existing=={'tool':'paper_codex_reply','identity':'original_request_id','resubmit':False}
    assert '不建替代工单' in value['mistaken_handoff']
    g=gateway(cfg,monkeypatch);send=Mock();reply=Mock(return_value={'request_id':'original-writing','state':'platform_queued'})
    monkeypatch.setattr(service,'send_message',send);monkeypatch.setattr(service,'read_reply',reply)
    assert g.call(existing['tool'],{'project_id':'study','request_id':'original-writing'})['request_id']=='original-writing'
    reply.assert_called_once_with(cfg,request_id='original-writing');send.assert_not_called()


@pytest.mark.parametrize('message',['请Codex把整稿翻译成中文。','请补齐中文构建缺失的字体依赖，写作仍由Chat完成。'])
def test_explicit_author_delegation_with_writing_words_is_not_keyword_blocked(cfg,monkeypatch,message):
    g=gateway(cfg,monkeypatch);send=Mock(return_value={'request_id':'explicit','state':'prepared'})
    monkeypatch.setattr(service,'send_message',send)
    result=g.call('paper_codex_send',{'project_id':'study','main':True,'authorized':True,
                                    'message':message,'request_id':'explicit','expected_config_revision':'a'*64})
    assert result['request_id']=='explicit'
    assert send.call_args.kwargs['message']==message and send.call_args.kwargs['main'] is True
    assert describe_codex(cfg)['writing_route']['delegation_requires']=='explicit_author_delegation_or_existing_scoped_authorization'


def test_reported_route_uses_real_tools_and_schema_not_incomplete_parameter_templates(cfg):
    value=describe(cfg)
    assert all(row['tool'] in BY_NAME for row in value['route'])
    assert value['delegation']['already_sent']['tool'] in BY_NAME
    assert all(set(row)=={'tool','status'} for row in value['route'])
    assert '全部必填字段' in value['tool_parameters'] and 'tool_guidance' in value['tool_parameters']
    # The real PDF contract needs request/revision identity as well as pdf_path.
    required=BY_NAME['paper_pdf_review']['inputSchema']['required']
    assert {'project_id','request_id','pdf_path','expected_revision'}<=set(required)
    validate({'project_id':'study','request_id':'preview','pdf_path':'draft/review.pdf','expected_revision':'b'*64},
             BY_NAME['paper_pdf_review']['inputSchema'])
    assert 'paper_build_plan' in BY_NAME and 'expected_input_sha256' in BY_NAME['paper_tex_build_submit']['inputSchema']['properties']


def test_maximum_project_target_inventory_keeps_new_context_small_and_scoped(cfg):
    base=cfg['execution_policy']['tex_targets']['current-en']
    cfg['execution_policy']['tex_targets']={f'target-{i}':{**base,'tex_path':f'draft/target-{i}.tex'} for i in range(256)}
    before=deepcopy(cfg);value=describe(cfg)
    assert len(json.dumps(value,ensure_ascii=False).encode())<4096
    assert 'registered_build_targets' not in value and 'target-255' not in json.dumps(value)
    assert cfg==before
