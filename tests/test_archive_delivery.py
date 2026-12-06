"""Archive transport checks bind language, original request and exact PDF bytes."""
import json
from pathlib import Path
import pytest
from paper_studio.gateway.download import describe_delivery, ui_resources
from paper_studio.security.policy import StudioError, atomic_json, sha, encoded
from paper_studio.versions.history import save_version
from publication_fixture import write_evidence


@pytest.fixture
def archived(tmp_path):
    paper = tmp_path / 'paper'; paper.mkdir()
    cfg = {'project_id':'fixture','project_root':str(paper),'artifact_root':str(paper/'builds'),
        'artifact_layout':'project-builds-v1','state_root':str(tmp_path/'state'),
        '_config_revision':'c'*64,
        'admission_profile':'paper-editor.v2'}
    builds = {}
    for index, language in enumerate(['en','zh']):
        bid = 'rb_'+str(index+1)*24; builds[language]=bid
        job = paper/'builds'/bid; source = job/'source'; output=job/'output'
        source.mkdir(parents=True);output.mkdir()
        tex = 'manuscripts/shortpaper/r02/main_'+language+'.tex'; raw = ('Source '+language).encode()
        (source/Path(tex).parent).mkdir(parents=True)
        (source/tex).write_bytes(raw)
        (paper/Path(tex).parent).mkdir(parents=True,exist_ok=True)
        (paper/tex).write_bytes(raw)
        pdf = Path(tex).stem+'.pdf'; pdfraw = b'%PDF-test-'+language.encode()
        (output/pdf).write_bytes(pdfraw)
        rows = [{'path':tex,'bytes':len(raw),'sha256':sha(raw)}]
        write_evidence(job,cfg,{'tex_path':tex,'expected_revision':sha(raw)},
                       {'files':rows,'bytes':len(raw),'sha256':sha(encoded(rows))},pdf_path=pdf)
    save_version(cfg,'shortpaper-r02',list(builds.values()),'Frozen bilingual manuscript')
    cfg['execution_policy'] = {'tex_targets':{language:{'tex_path':'manuscripts/shortpaper/r02/main_'+language+'.tex'} for language in ['en','zh']}}
    return cfg, builds


def test_live_output_change_only_defers_optional_status_tail(tmp_path, monkeypatch):
    from paper_studio.provider import jobs
    from paper_studio.security.policy import StudioError

    bid = 'rb_' + '1'*24
    output = tmp_path / bid / 'output'
    output.mkdir(parents=True)
    (output/'stdout.log').write_text('compiling')
    cfg = {'artifact_root': str(tmp_path), 'artifact_layout': 'project-builds-v1'}
    state = {'status': 'running'}
    monkeypatch.setattr(jobs, '_lifecycle_status', lambda *args: dict(state))

    def changing(*args):
        raise StudioError('REVISION_CONFLICT', 'Input changed during capture')
    monkeypatch.setattr(jobs, 'safe_read', changing)
    result = jobs.read_status(cfg, bid, tail_lines=10)
    assert result['status'] == 'running' and result['engine_log_tail_status'] == 'retry_after_write'
    assert result['engine_log_tail'] == []
    state['status'] = 'completed'
    with pytest.raises(StudioError) as error:
        jobs.read_status(cfg, bid, tail_lines=10)
    assert error.value.code == 'REVISION_CONFLICT'


def test_download_accepts_whole_archive_without_chapter_workflow(archived):
    cfg, builds = archived
    result = describe_delivery(cfg,{'version':'shortpaper-r02','build_ids':builds})
    assert result['source_type'] == 'immutable_version_archive'
    assert result['version'] == 'shortpaper-r02'
    assert result['files']['en']['filename'] == 'shortpaper-r02-en.pdf'
    assert ui_resources(cfg)


def test_archive_rejects_swapped_or_unselected_builds(archived):
    cfg, builds = archived
    with pytest.raises(StudioError):
        describe_delivery(cfg,{'version':'shortpaper-r02','build_ids':{'en':builds['zh'],'zh':builds['en']}})
    with pytest.raises(StudioError):
        describe_delivery(cfg,{'version':'shortpaper-r02','build_ids':{**builds,'en':'rb_'+'f'*24}})


def test_archive_rejects_changed_source_and_request(archived):
    cfg, builds = archived
    job = Path(cfg['artifact_root'])/builds['en']
    (job/'source/manuscripts/shortpaper/r02/main_en.tex').write_text('Changed after archive')
    with pytest.raises(StudioError,match='Input snapshot changed'):
        describe_delivery(cfg,{'version':'shortpaper-r02','build_ids':builds})
    record=json.loads((job/'request.json').read_text());record['request']['tex_path']='other_en.tex'
    atomic_json(job/'request.json',record)
    with pytest.raises(StudioError,match='archived original'):
        describe_delivery(cfg,{'version':'shortpaper-r02','build_ids':builds})


def test_archive_rejects_ambiguous_selector_and_missing_revision(archived):
    cfg, builds = archived
    with pytest.raises(StudioError):describe_delivery(cfg,{'version':'shortpaper-r02','section_id':'x','build_ids':builds})
    with pytest.raises(StudioError):describe_delivery(cfg,{'build_ids':builds})


def test_old_host_selector_uses_registered_archive_with_explicit_scope(archived):
    cfg, builds = archived
    result = describe_delivery(cfg,{'section_id':'shortpaper','revision':'r02','build_ids':builds})
    assert result['source_type'] == 'immutable_version_archive'
    assert result['version'] == 'shortpaper-r02'
    assert result['request_compatibility'] == 'registered_manuscript_pair'
    assert not (Path(cfg['project_root'])/'chapters').exists()
    with pytest.raises(StudioError):
        describe_delivery(cfg,{'section_id':'shortpaper','revision':'r02','build_ids':{'en':builds['zh'],'zh':builds['en']}})


def test_old_host_selector_requires_both_registered_exact_targets(archived):
    cfg, builds = archived
    del cfg['execution_policy']['tex_targets']['zh']
    with pytest.raises(StudioError):
        describe_delivery(cfg,{'section_id':'shortpaper','revision':'r02','build_ids':builds})
