"""Offline regression: Drive field projection must expose trash status before linking."""
from urllib.parse import parse_qs,urlsplit
import pytest
from paper_studio.drive import verify

@pytest.fixture
def metadata_drive(monkeypatch):
    state={'trashed':False,'mime':'application/pdf','fields':[],'requests':[]}
    class MetadataDrive:
        def __init__(self, credential, **options):
            assert credential=='fixture-unused-credential'
            assert options['persist_access_token'] is False
        def request(self, method, path):
            assert method=='GET'
            state['requests'].append(path)
            if path=='drive/v3/about?fields=kind':
                return {'kind':'drive#about'}
            url=urlsplit(path)
            assert url.path=='drive/v3/files/fixture-file'
            fields=parse_qs(url.query)['fields'][0].split(',')
            state['fields'].append(fields)
            raw={'id':'fixture-file','name':'review.pdf','mimeType':state['mime'],
                 'parents':['fixture-parent'],'size':'20','trashed':state['trashed'],
                 'webViewLink':'https://example.invalid/not-a-review-link'}
            return {key:value for key,value in raw.items() if key in fields}
    monkeypatch.setattr(verify,'Drive',MetadataDrive)
    return state

def inspect():
    return verify.verify({'project_id':'fixture-paper','drive_oauth_file':'fixture-unused-credential'},
                         file_ids=['fixture-file'])['files'][0]

@pytest.mark.parametrize('mime',['application/pdf','application/vnd.google-apps.folder'])
def test_trashed_object_cannot_be_reported_as_available_review(metadata_drive,mime):
    metadata_drive.update(trashed=True,mime=mime)
    result=inspect()
    assert result['status']=='failed'
    assert result['error_code']=='DRIVE_READBACK_MISMATCH'
    assert not any(key in result for key in ('url','navigation_url','metadata_verified'))

@pytest.mark.parametrize('mime',['application/pdf','image/png'])
def test_available_review_keeps_same_canonical_link_without_permissions_writes(metadata_drive,mime):
    metadata_drive.update(mime=mime)
    result=inspect()
    assert result['status']=='verified'
    assert result['url']=='https://drive.google.com/file/d/fixture-file/view?usp=drivesdk'
    assert result['access_verified'] is True
    assert len(metadata_drive['requests'])==2

def test_readonly_metadata_request_includes_trash_status(metadata_drive):
    inspect()
    assert 'trashed' in metadata_drive['fields'][0]

