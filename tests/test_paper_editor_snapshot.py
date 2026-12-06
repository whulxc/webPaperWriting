"""Synthetic package capture must never attest different source bytes."""
import hashlib
import json
from pathlib import Path
import zipfile
import pytest
from management import paper_editor_package as package

@pytest.fixture
def source(tmp_path, monkeypatch):
    root=tmp_path/'source'
    files={'SKILL.md':b'---\nname: paper-editor\n---\nSynthetic.\n',
      'agents/openai.yaml':b'interface:\n  display_name: "Synthetic"\n',
      'references/anti-defensive-writing.md':b'---\nname: anti-defensive-writing\n---\nSynthetic.\n',
      'references/anti-defensive-writing-LICENSE.md':b'Synthetic license.\n'}
    for name,raw in files.items():
        path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
    monkeypatch.setattr(package,'SOURCE',root)
    return root


def test_standalone_refuses_source_changed_after_manifest_before_output(source,tmp_path,monkeypatch):
    original=package.source_manifest
    def changed():
        manifest=original()
        (source/'SKILL.md').write_bytes(b'Changed after hashing.\n')
        return manifest
    monkeypatch.setattr(package,'source_manifest',changed)
    output=tmp_path/'output'
    with pytest.raises(ValueError,match='source changed'):
        package.package(output)
    assert not output.exists()


def test_packaged_source_and_generated_style_use_one_validated_snapshot(source,tmp_path,monkeypatch):
    original=package.style_component
    def mutate_after_capture(*args,**kwargs):
        (source/'SKILL.md').write_bytes(b'Later author edit.\n')
        (source/'agents/openai.yaml').write_bytes(b'Later prompt.\n')
        (source/'references/anti-defensive-writing.md').write_bytes(b'Later rulebook.\n')
        return original(*args,**kwargs)
    monkeypatch.setattr(package,'style_component',mutate_after_capture)
    result=package.package(tmp_path/'output')
    with zipfile.ZipFile(result['archive']) as archive:
        for name,expected in result['source_manifest']['files'].items():
            assert hashlib.sha256(archive.read('skills/paper-editor/'+name)).hexdigest()==expected
        assert archive.read('skills/anti-defensive-writing/SKILL.md')==archive.read('skills/paper-editor/references/anti-defensive-writing.md')
        assert 'Later prompt' not in archive.read('agents/openai.yaml').decode()


def test_package_is_reproducible_and_receipt_matches_actual_zip(source,tmp_path):
    first=package.package(tmp_path/'first');second=package.package(tmp_path/'second')
    assert Path(first['archive']).read_bytes()==Path(second['archive']).read_bytes()
    assert first['sha256']==hashlib.sha256(Path(first['archive']).read_bytes()).hexdigest()


def test_app_overlay_refuses_changed_source_before_output(source,tmp_path,monkeypatch):
    release='pluginrel_'+'0'*32
    contents={'.codex-plugin/plugin.json':json.dumps({'name':'fixture','version':'1.0.0','skills':'./skills','apps':['./.app.json']}),'.app.json':json.dumps({'apps':[{'name':'fixture'}]})}
    snapshot=tmp_path/'snapshot.json'
    snapshot.write_text(json.dumps({'plugin':{'name':'fixture','version':'1.0.0','plugin_id':'fixture','current_release_id':release},'contents':contents,'files':[{'path':name} for name in contents]}))
    original=package.source_manifest
    def changed():
        manifest=original()
        (source/'SKILL.md').write_bytes(b'Changed after hashing.\\n')
        return manifest
    monkeypatch.setattr(package,'source_manifest',changed)
    output=tmp_path/'app-output'
    with pytest.raises(ValueError,match='source changed'):
        package.app_skill_package(output,snapshot=snapshot,expected_release_id=release,plugin_version='1.0.1')
    assert not output.exists()


@pytest.mark.parametrize('mode',['standalone','app'])
@pytest.mark.parametrize('member',[
    'skills/paper-editor/SKILL.md',
    'skills/anti-defensive-writing/SKILL.md',
    '.codex-plugin/plugin.json',
])
def test_wrong_final_bytes_keep_existing_archive_and_receipt(source,tmp_path,monkeypatch,mode,member):
    output=tmp_path/'output';output.mkdir()
    release='pluginrel_'+'0'*32
    if mode=='app':
        archive=output/f'paper-editor-{package.VERSION}-app-1.0.1-skills.zip'
        receipt=output/'app-skill-package-receipt.json'
        contents={'.codex-plugin/plugin.json':json.dumps({'name':'fixture','version':'1.0.0','skills':'./skills','apps':['./.app.json']}),'.app.json':json.dumps({'apps':[{'name':'fixture'}]})}
        snapshot=tmp_path/'snapshot.json'
        snapshot.write_text(json.dumps({'plugin':{'name':'fixture','version':'1.0.0','plugin_id':'fixture','current_release_id':release},'contents':contents,'files':[{'path':name} for name in contents]}))
        operation=lambda:package.app_skill_package(output,snapshot=snapshot,expected_release_id=release,plugin_version='1.0.1')
    else:
        archive=output/f'paper-editor-{package.VERSION}.zip'
        receipt=output/'package-receipt.json'
        operation=lambda:package.package(output)
    archive.write_bytes(b'previous verified archive')
    receipt.write_bytes(b'previous matching receipt')
    original=zipfile.ZipFile.writestr
    def corrupted(zipped,info,raw,*args,**kwargs):
        if info.filename==member:raw=b'wrong final bytes'
        return original(zipped,info,raw,*args,**kwargs)
    monkeypatch.setattr(zipfile.ZipFile,'writestr',corrupted)
    with pytest.raises(ValueError,match='final member mismatch'):
        operation()
    assert archive.read_bytes()==b'previous verified archive'
    assert receipt.read_bytes()==b'previous matching receipt'
    assert not list(output.glob('.*.tmp'))


def test_crc_rejection_is_explicit_and_never_publishes(source,tmp_path,monkeypatch):
    monkeypatch.setattr(zipfile.ZipFile,'testzip',lambda self:'synthetic-bad-member')
    output=tmp_path/'output'
    with pytest.raises(ValueError,match='ZIP failed verification'):
        package.package(output)
    assert list(output.iterdir())==[]


def test_final_member_verification_survives_python_optimization(tmp_path):
    import subprocess,sys
    script="""
from pathlib import Path
import hashlib,sys,zipfile
from management.paper_editor_package import publish_verified_archive
output=Path(sys.argv[1])
files={'skills/paper-editor/SKILL.md':b'synthetic source','skills/anti-defensive-writing/SKILL.md':b'synthetic style'}
manifest={'files':{'SKILL.md':hashlib.sha256(b'synthetic source').hexdigest()}}
original=zipfile.ZipFile.writestr
def corrupt(zipped,info,raw,*args,**kwargs):
    if info.filename=='skills/anti-defensive-writing/SKILL.md':raw=b'wrong style'
    return original(zipped,info,raw,*args,**kwargs)
zipfile.ZipFile.writestr=corrupt
try:publish_verified_archive(output,files,manifest)
except ValueError:pass
else:raise RuntimeError('optimized Python accepted wrong final bytes')
if output.exists():raise RuntimeError('failed validation published an archive')
"""
    result=subprocess.run([sys.executable,'-O','-B','-c',script,str(tmp_path/'optimized.zip')],capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def _app_snapshot(tmp_path):
    release='pluginrel_'+'0'*32
    contents={'.codex-plugin/plugin.json':json.dumps({'name':'fixture','version':'1.0.0','skills':'./skills','apps':['./.app.json']}),'.app.json':json.dumps({'apps':[{'name':'fixture'}]})}
    path=tmp_path/'app-snapshot.json'
    path.write_text(json.dumps({'plugin':{'name':'fixture','version':'1.0.0','plugin_id':'fixture','current_release_id':release},'contents':contents,'files':[{'path':name} for name in contents]}))
    return path,release


@pytest.mark.parametrize('mode',['standalone','app'])
@pytest.mark.parametrize('phase',['before_replace','after_replace'])
def test_receipt_failure_never_mixes_archive_identity_and_retry_is_idempotent(source,tmp_path,monkeypatch,mode,phase):
    output=tmp_path/'output';snapshot,release=_app_snapshot(tmp_path)
    if mode=='standalone':
        operation=lambda:package.package(output)
        receipt_path=output/'package-receipt.json'
    else:
        operation=lambda:package.app_skill_package(output,snapshot=snapshot,expected_release_id=release,plugin_version='1.0.1')
        receipt_path=output/'app-skill-package-receipt.json'
    old=operation();old_archive=Path(old['archive']);old_bytes=old_archive.read_bytes()
    alias=Path(old['compatibility_alias']['path'])
    # Simulate the previous release's receipt pointing at its fixed ZIP.
    legacy={**old,'archive':str(alias)};receipt_path.write_text(json.dumps(legacy))
    (output/'keep-author-file.txt').write_bytes(b'keep untouched')
    (source/'SKILL.md').write_bytes(b'---\nname: paper-editor\n---\nNext source.\n')
    original=package.os.replace
    def interrupted(src,dest):
        if Path(dest)==receipt_path:
            if phase=='after_replace':original(src,dest)
            raise OSError('synthetic interrupted receipt commit')
        return original(src,dest)
    with monkeypatch.context() as change:
        change.setattr(package.os,'replace',interrupted)
        with pytest.raises(OSError):operation()
    current=json.loads(receipt_path.read_text())
    assert hashlib.sha256(Path(current['archive']).read_bytes()).hexdigest()==current['sha256']
    assert old_archive.read_bytes()==old_bytes
    assert alias.read_bytes()==old_bytes
    assert (output/'keep-author-file.txt').read_bytes()==b'keep untouched'
    retried=operation();again=operation()
    assert retried==again
    assert retried['archive']!=str(alias)
    assert Path(retried['archive']).read_bytes()==alias.read_bytes()
    assert json.loads(receipt_path.read_text())==retried
    assert not list(output.glob('.*.tmp'))


@pytest.mark.parametrize('mode',['standalone','app'])
def test_compatibility_alias_failure_keeps_formal_receipt_and_can_be_recovered(source,tmp_path,monkeypatch,mode):
    output=tmp_path/'output';snapshot,release=_app_snapshot(tmp_path)
    if mode=='standalone':operation=lambda:package.package(output)
    else:operation=lambda:package.app_skill_package(output,snapshot=snapshot,expected_release_id=release,plugin_version='1.0.1')
    initial=operation();alias=Path(initial['compatibility_alias']['path']);old=alias.read_bytes()
    (source/'SKILL.md').write_bytes(b'---\nname: paper-editor\n---\nChanged source.\n')
    original=package.os.replace
    with monkeypatch.context() as change:
        def blocked(src,dest):
            if Path(dest)==alias:raise PermissionError('synthetic fixed ZIP opened by a reader')
            return original(src,dest)
        change.setattr(package.os,'replace',blocked)
        result=operation()
    assert alias.read_bytes()==old
    assert hashlib.sha256(Path(result['archive']).read_bytes()).hexdigest()==result['sha256']
    assert result['compatibility_alias']['authoritative'] is False
    assert operation()==result
    assert alias.read_bytes()==Path(result['archive']).read_bytes()


def test_concurrent_processes_keep_receipt_and_alias_in_commit_order(source,tmp_path):
    import subprocess,sys,shutil
    second=tmp_path/'second';shutil.copytree(source,second)
    (second/'SKILL.md').write_bytes(b'---\nname: paper-editor\n---\nDifferent source.\n')
    output=tmp_path/'output'
    script="""
from pathlib import Path
import json,sys
from management import paper_editor_package as package
package.SOURCE=Path(sys.argv[1])
print(json.dumps(package.package(sys.argv[2])))
"""
    children=[subprocess.Popen([sys.executable,'-B','-c',script,str(root),str(output)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for root in [source,second,source]]
    results=[]
    for child in children:
        stdout,stderr=child.communicate(timeout=30)
        assert child.returncode==0,stderr
        results.append(json.loads(stdout))
    current=json.loads((output/'package-receipt.json').read_text())
    assert current in results
    assert Path(current['archive']).read_bytes()==Path(current['compatibility_alias']['path']).read_bytes()
    for result in results:assert hashlib.sha256(Path(result['archive']).read_bytes()).hexdigest()==result['sha256']
    assert len({result['archive'] for result in results})==2
    assert not list(output.glob('.*.tmp'))


def test_explicit_live_release_cannot_use_mismatched_historical_snapshot(source,tmp_path):
    original=package.package(tmp_path/'original')
    with zipfile.ZipFile(original['archive']) as zipped:
        contents={name:zipped.read(name).decode() for name in ['plugin.json','.codex-plugin/plugin.json']}
    snapshot=tmp_path/'historical.json'
    snapshot.write_text(json.dumps({'plugin':{'plugin_id':'fixture','version':package.VERSION,'current_release_id':'pluginrel_'+'0'*32},'contents':contents,'files':[]}))
    output=tmp_path/'refused'
    with pytest.raises(ValueError,match='matching snapshot'):
        package.package(output,'pluginrel_'+'a'*32,migration_snapshot=snapshot)
    assert not output.exists()
    # Historical provenance alone remains supported and does not claim a live release.
    historical=package.package(tmp_path/'historical-only',migration_snapshot=snapshot)
    assert historical['expected_release_id'] is None
    assert historical['original_snapshot_release_id']=='pluginrel_'+'0'*32
    # Explicit standalone live expectations without a migration snapshot retain the existing API.
    live=package.package(tmp_path/'no-snapshot','pluginrel_'+'a'*32)
    assert live['expected_release_id']=='pluginrel_'+'a'*32
