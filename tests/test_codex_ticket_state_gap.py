"""Offline gap-state tests: an authenticated original ticket is not a new send."""
from copy import deepcopy
import hashlib,hmac,json
from pathlib import Path
import pytest
from paper_studio.codex_sessions import service,recovery
from paper_studio.codex_sessions.client import SessionError

TARGET='11111111-1111-4111-8111-111111111111'
RID='fixture-gap'
BODY='private fixture original body - must not appear in recovery metadata'

@pytest.fixture
def gap(tmp_path,monkeypatch):
    binding={'schema':service.SCHEMA,'project_id':'fixture-paper','host':'windows-app',
      'app_project_id':'33333333-3333-4333-8333-333333333333','cwd':r'C:\research\fixture',
      'codex_home':r'C:\fixture-codex','executable':r'C:\fixture\codex.exe',
      'host_python':r'C:\fixture\python.exe','state_root':r'C:\fixture-private',
      'default_thread_id':TARGET,'allow_new':False,'sandbox':'read-only'}
    cfg={'project_id':'fixture-paper','codex_sessions':binding}
    launches=[]
    monkeypatch.setattr(service,'_on_windows',lambda:True)
    monkeypatch.setattr(service,'_check_program',lambda _:None)
    monkeypatch.setattr(service,'_state_root',lambda _:tmp_path)
    monkeypatch.setattr(service,'_launch',lambda p:launches.append(p))
    first=service.send_message(cfg,message=BODY,request_id=RID)
    request=tmp_path/(RID+'.request.json')
    state=tmp_path/(RID+'.state.json')
    original=request.read_bytes()
    state.unlink()
    launches.clear()
    monkeypatch.setattr(service,'_launch',lambda *_:pytest.fail('orphan cannot launch'))
    monkeypatch.setattr(service,'_client',lambda *_:pytest.fail('orphan cannot access native server'))
    return cfg,tmp_path,request,state,original,first

def resign(request,payload):
    signature=hmac.new(service._signing_key(request.parent),service.encoded(payload),hashlib.sha256).hexdigest()
    service._save(request,{'payload':payload,'signature':signature})

@pytest.mark.parametrize('operation',['read','send'])
def test_signed_gap_has_explicit_recovery_status_without_resend(gap,operation):
    cfg,root,request,state,original,_=gap
    for _ in range(2):
        value=(service.read_reply(cfg,request_id=RID) if operation=='read'
               else service.send_message(cfg,message=BODY,request_id=RID))
        assert value['state']=='recovery_required'
        assert value['error_code']=='REQUEST_STATE_MISSING'
        assert value['execution_status']=='unknown' and value['needs_attention'] is True
        assert value['next_action']['resubmit'] is False
        assert 'tool' not in value['next_action']
        assert BODY not in json.dumps(value) and 'binding' not in value and 'fingerprint' not in value
    assert request.read_bytes()==original and not state.exists()
    assert RID not in recovery._snapshot(root)[0]

def test_genuinely_absent_ticket_remains_not_found(gap):
    cfg,root,request,*_=gap
    request.unlink()
    with pytest.raises(SessionError) as found:service.read_reply(cfg,request_id=RID)
    assert found.value.code=='REQUEST_NOT_FOUND'

@pytest.mark.parametrize('operation',['read','send'])
@pytest.mark.parametrize('bad',['json','envelope','signature','signature-type'])
def test_invalid_packages_are_not_mislabeled_recovery(gap,operation,bad):
    cfg,root,request,state,_,_=gap
    packet=service._read(request)
    if bad=='json':request.write_bytes(b'{broken')
    elif bad=='envelope':request.write_text('[]')
    else:
        packet['signature']=('0'*64 if bad=='signature' else [])
        service._save(request,packet)
    with pytest.raises(SessionError) as found:
        if operation=='read':service.read_reply(cfg,request_id=RID)
        else:service.send_message(cfg,message=BODY,request_id=RID)
    assert found.value.code=='REQUEST_SIGNATURE_INVALID'
    assert BODY not in str(found.value) and not state.exists()

@pytest.mark.parametrize('change,code',[
 ('project','PROJECT_DENIED'),('request','REQUEST_CONFLICT'),('fingerprint','REQUEST_CONFLICT'),
 ('binding','PROJECT_BINDING_CHANGED'),('source','PROJECT_BINDING_CHANGED')])
def test_valid_signatures_cannot_disclose_another_ticket_scope(gap,change,code):
    cfg,root,request,state,_,_=gap
    payload=service._read(request)['payload']
    if change=='project':payload['selection']['project_id']='another-project'
    elif change=='request':payload['selection']['request_id']='another-request'
    elif change=='fingerprint':payload['fingerprint']='0'*64
    elif change=='binding':payload['binding']['cwd']=r'C:\research\another'
    elif change=='source':
        cfg['_config_path']=r'C:\fixture\current.json'
        payload['binding_file']=r'C:\fixture\another.json'
    if change in {'project','request'}:
        payload['fingerprint']=hashlib.sha256(service.encoded(payload['selection'])).hexdigest()
    resign(request,payload)
    with pytest.raises(SessionError) as found:service.read_reply(cfg,request_id=RID)
    assert found.value.code==code
    assert BODY not in str(found.value) and not state.exists()

def test_changed_send_body_conflicts_with_signed_gap(gap):
    cfg,*_=gap
    with pytest.raises(SessionError) as found:
        service.send_message(cfg,message='different',request_id=RID)
    assert found.value.code=='REQUEST_CONFLICT'

def test_request_still_being_recorded_is_not_reported_missing(gap):
    cfg,root,_,state,*_=gap
    with service._lock(root/(RID+'.lock')):
        with pytest.raises(SessionError) as found:service.read_reply(cfg,request_id=RID)
    assert found.value.code=='REQUEST_IN_PROGRESS' and not state.exists()

def test_full_completed_ticket_keeps_existing_reply_and_send_replay(gap):
    cfg,root,request,state,_,first=gap
    payload=service._read(request)['payload']
    completed={**first,'fingerprint':payload['fingerprint'],'state':'completed',
      'turn_id':'fixture-turn','assistant_text':'complete original reply','reply_complete':True}
    service._save(state,completed)
    reply=service.read_reply(cfg,request_id=RID)
    same=service.send_message(cfg,message=BODY,request_id=RID)
    assert reply==same
    assert reply['state']=='completed' and reply['turn_id']=='fixture-turn'
    assert reply['assistant_text']=='complete original reply'

def test_state_created_before_gap_lock_is_read_normally(gap,monkeypatch):
    cfg,root,request,state,_,first=gap
    lock=service._try_lock
    class LateState:
        def __enter__(self):
            payload=service._read(request)['payload']
            service._save(state,{**first,'fingerprint':payload['fingerprint'],'state':'completed',
              'reply_complete':True,'turn_id':'fixture-turn','assistant_text':'late state'})
            self.context=lock(root/(RID+'.lock'))
            return self.context.__enter__()
        def __exit__(self,*args):return self.context.__exit__(*args)
    monkeypatch.setattr(service,'_try_lock',lambda _:LateState())
    result=service.read_reply(cfg,request_id=RID)
    assert result['state']=='completed' and result['assistant_text']=='late state'

def test_automatic_recovery_never_promotes_or_launches_state_less_ticket(gap):
    cfg,root,request,state,original,_=gap
    source=root/'fixture-connection.json'
    raw=service.encoded(cfg)
    source.write_bytes(raw)
    cfg.update(_config_path=str(source),_config_revision=hashlib.sha256(raw).hexdigest())
    result=recovery.recover_pending(cfg)
    assert result['checked']==0 and result['launch_requested']==0
    assert request.read_bytes()==original and not state.exists()

@pytest.mark.parametrize('which',['request','state'])
def test_symlink_cannot_be_mistaken_for_an_orphan(gap,which):
    cfg,root,request,state,*_=gap
    outside=root/'untrusted.json'
    outside.write_text('{}')
    if which=='request':
        request.unlink()
        request.symlink_to(outside)
    else:state.symlink_to(root/'missing-target.json')
    with pytest.raises(SessionError) as found:service.read_reply(cfg,request_id=RID)
    assert found.value.code=='PRIVATE_STATE_INVALID'

