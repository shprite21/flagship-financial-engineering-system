import base64
import pytest
from fastapi.testclient import TestClient
from flagship_api import app

def test_engine_auth_and_private_review_lifecycle(tmp_path,monkeypatch):
    monkeypatch.setenv('Q_ENGINE_TOKEN','only-fixture')
    monkeypatch.setenv('Q_PERSONAL_DATA',str(tmp_path))
    client=TestClient(app)
    path='/api/portfolio/personal'
    assert client.get(path+'/batches').status_code==403
    client.headers.update({'x-q-engine-token':'only-fixture'})
    raw=b"kind,date,amount\ndeposit,2026-04-01,1000"
    up=client.post(path+'/upload',json={'data':base64.b64encode(raw).decode()})
    assert up.status_code==200
    assert up.headers['cache-control']=='no-store'
    payload={'file':up.json()['file']}
    draft=client.post(path+'/preview',json=payload).json()
    assert client.post(path+'/view',json={}).json()['empty']
    assert client.post(path+'/batches/'+draft['id']+'/confirm',json={}).json()['counts']['accepted']==1
    assert client.post(path+'/view',json={}).json()['overview']['cash']==1000
    assert client.post(path+'/upload',json={'data':'bad'}).status_code==422
