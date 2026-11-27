import argparse
import asyncio
import json
from app.config import Settings
from app.db import get_db
from app.main import app, tracker
from scripts import check_live


def prepare(client,monkeypatch):
    session_generator=app.dependency_overrides[get_db]()
    session=next(session_generator)
    adapter=app.dependency_overrides[tracker](session)
    monkeypatch.setattr(check_live,'KeitaroClient',lambda settings:adapter)
    monkeypatch.setattr(check_live,'get_settings',lambda:Settings(_env_file=None,keitaro_api_key='test-key'))
    return session_generator


def test_full_acceptance_script_modifies_only_its_new_campaign(client,campaign_body,monkeypatch,tmp_path):
    previous=client.post('/api/campaigns',json=campaign_body).json()
    previous_streams=client.get(f"/api/campaigns/{previous['id']}/streams").json()
    sessions=prepare(client,monkeypatch)
    try:
        path=tmp_path/'report.json'
        asyncio.run(check_live.check(argparse.Namespace(write=True,campaign_name='test_gaifullina_acceptance',report=path)))
        report=json.loads(path.read_text())
        assert len(report['checks']) == 7
        assert report['campaign_id'] != previous['id']
        streams=client.get(f"/api/campaigns/{report['campaign_id']}/streams").json()
        assert streams[1]['offers'] == [{'offer_id':101,'share':100,'state':'active'}]
        assert client.get(f"/api/campaigns/{previous['id']}/streams").json() == previous_streams
    finally:
        sessions.close()


def test_read_only_acceptance_script_does_not_create_anything(client,monkeypatch,tmp_path):
    sessions=prepare(client,monkeypatch)
    try:
        asyncio.run(check_live.check(argparse.Namespace(write=False,campaign_name=None,report=tmp_path/'report.json')))
        assert client.get('/api/campaigns').json() == []
    finally:
        sessions.close()
