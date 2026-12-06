"""Scoped notices travel with original skills without relicensing an existing App."""
from pathlib import Path
import json
import shutil
import zipfile
import pytest
from management import paper_editor_package as package

@pytest.fixture
def licensed_source(tmp_path,monkeypatch):
    source=tmp_path/'source';shutil.copytree(package.SOURCE,source)
    (source/'LICENSE').write_bytes(b'Synthetic Apache-2.0 fixture, not a real license grant.\n')
    (source/'NOTICE').write_bytes(b'Synthetic original skill notice; third-party MIT terms retained.\n')
    monkeypatch.setattr(package,'SOURCE',source)
    return source


def app_snapshot(tmp_path,*,legacy=False):
    release='pluginrel_'+'a'*32
    overlay={'name':'fixture','version':'1.0.0','apps':['./.app.json'],'skills':'./skills'}
    contents={'.codex-plugin/plugin.json':json.dumps(overlay),'.app.json':json.dumps({'apps':[{'name':'fixture'}]}),
              'LICENSE':'Existing independent App license fixture.','NOTICE':'Existing independent App notice fixture.'}
    if not legacy:
        contents['plugin.json']=json.dumps({'name':'fixture','version':'1.0.0','extensions':{'com.openai':{'interface':{'defaultPrompt':['Keep prompt']}}}})
    value={'plugin':{'name':'fixture','version':'1.0.0','plugin_id':'fixture','current_release_id':release},'contents':contents,'files':[{'path':name} for name in contents]}
    path=tmp_path/'snapshot.json';path.write_text(json.dumps(value),encoding='utf-8')
    return path,value,release


def test_standalone_carries_root_and_scoped_notices_and_keeps_mit_rulebook(licensed_source,tmp_path):
    result=package.package(tmp_path/'output')
    with zipfile.ZipFile(result['archive']) as archive:
        for name in ['LICENSE','NOTICE']:
            assert archive.read(name)==(licensed_source/name).read_bytes()
            assert archive.read('skills/paper-editor/'+name)==archive.read(name)
        assert (licensed_source/'references/anti-defensive-writing-LICENSE.md').read_bytes() in archive.read('skills/anti-defensive-writing/references/UPSTREAM-LICENSE.md')
        assert archive.read('skills/anti-defensive-writing/SKILL.md')==(licensed_source/'references/anti-defensive-writing.md').read_bytes()
    assert result['licenses']['mode']=='standalone_root_and_skill'
    installed=tmp_path/'installed';package.install(installed,backup_root=tmp_path/'backups')
    for name in ['LICENSE','NOTICE']:assert (installed/name).read_bytes()==(licensed_source/name).read_bytes()


@pytest.mark.parametrize('legacy',[False,True])
def test_app_skill_overlay_scopes_new_notices_without_overwriting_root_terms(licensed_source,tmp_path,legacy):
    path,before,release=app_snapshot(tmp_path,legacy=legacy)
    result=package.app_skill_package(tmp_path/'output',snapshot=path,expected_release_id=release,plugin_version='1.0.1')
    with zipfile.ZipFile(result['archive']) as archive:
        assert 'LICENSE' not in archive.namelist() and 'NOTICE' not in archive.namelist()
        merged={**before['contents'],**{name:archive.read(name).decode('utf-8') for name in archive.namelist()}}
        assert merged['LICENSE']==before['contents']['LICENSE'] and merged['NOTICE']==before['contents']['NOTICE']
        for name in ['LICENSE','NOTICE']:assert archive.read('skills/paper-editor/'+name)==(licensed_source/name).read_bytes()
        assert merged['.app.json']==before['contents']['.app.json']
    assert result['licenses']['mode']=='scoped_skill_only'
    assert json.loads(path.read_text())==before


def test_standalone_migration_keeps_existing_root_license_scope(licensed_source,tmp_path):
    path,before,release=app_snapshot(tmp_path)
    result=package.package(tmp_path/'output',migration_snapshot=path,expected_release_id=release,plugin_version='1.0.1',preserve_presentation=True)
    with zipfile.ZipFile(result['archive']) as archive:
        assert 'LICENSE' not in archive.namelist() and 'NOTICE' not in archive.namelist()
        for name in ['LICENSE','NOTICE']:assert archive.read('skills/paper-editor/'+name)==(licensed_source/name).read_bytes()
    assert result['licenses']['mode']=='scoped_skill_only'


@pytest.mark.parametrize('missing',['LICENSE','NOTICE'])
def test_partial_scoped_license_pair_fails_before_output(licensed_source,tmp_path,missing):
    (licensed_source/missing).unlink()
    output=tmp_path/'output'
    with pytest.raises(ValueError):package.package(output)
    assert not output.exists()


def test_legacy_unlicensed_fixture_retains_existing_packaging_behavior(licensed_source,tmp_path,monkeypatch):
    legacy=tmp_path/'legacy-source'
    for name in ['agents/openai.yaml','references/anti-defensive-writing.md','references/anti-defensive-writing-LICENSE.md']:
        path=legacy/name;path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(licensed_source/name,path)
    (legacy/'SKILL.md').write_bytes(b'---\nname: paper-editor\n---\nSynthetic pre-license fixture.\n')
    monkeypatch.setattr(package,'SOURCE',legacy)
    result=package.package(tmp_path/'output')
    assert result['licenses']=={'mode':'legacy_source_without_scoped_notices','files':{}}
    with zipfile.ZipFile(result['archive']) as archive:
        assert 'LICENSE' not in archive.namelist() and 'NOTICE' not in archive.namelist()


def test_public_source_scoped_license_and_notice_have_the_authorized_bounds():
    source=package.SOURCE
    documentation=package.ROOT/'distribution' if (package.ROOT/'distribution/pyproject.toml').is_file() else package.ROOT
    assert (source/'LICENSE').read_bytes()==(documentation/'LICENSE').read_bytes()
    notice=(source/'NOTICE').read_text(encoding='utf-8')
    assert 'Apache' in notice and 'MIT' in notice
    assert 'anti-defensive-writing' in notice.lower()
