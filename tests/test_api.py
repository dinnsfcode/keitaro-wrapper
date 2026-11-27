import asyncio
import pytest
from app.config import Settings
from app.keitaro import KeitaroClient, TrackerError
from tests.fakes import FakeTracker


def create(client, body):
    response = client.post('/api/campaigns', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def draft_offer(id, share=0, **kwargs):
    return {'offer_id':id,'share':share,**kwargs}


def test_create_two_flows_and_settings(client,campaign_body):
    c = create(client,campaign_body)
    assert (c['domain_id'],c['group_id'],c['traffic_source_id'],c['type']) == (1813,10332,836,'position')
    streams = client.get(f"/api/campaigns/{c['id']}/streams").json()
    assert len(streams) == 2
    geo, offers = streams
    assert geo['position'] < offers['position']
    assert geo['type'] == 'regular' and geo['schema'] == 'redirect'
    assert geo['action_payload'] == 'https://google.com'
    assert geo['filters'] == [{'name':'country','mode':'accept','payload':['DE']}]
    assert offers['type'] == 'default'
    assert offers['offers'] == [{'offer_id':101,'share':100,'state':'active'}]
    assert client.get('/api/operations').json()[0]['status'] == 'success'


def test_save_replaces_full_list_preserves_geo_and_checks_conflict(client,campaign_body):
    c = create(client,campaign_body)
    base = f"/api/campaigns/{c['id']}"
    geo, stream = client.get(base+'/streams').json()
    path = base+f"/streams/{stream['id']}/offers"
    body = {'revision':stream['revision'],'offers':[draft_offer(101),draft_offer(102),draft_offer(103,25,pinned=True)]}
    response = client.put(path,json=body)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert [o['share'] for o in saved['offers']] == [38,37,25]
    assert all(set(o) == {'offer_id','share','state'} for o in saved['offers'])
    assert client.get(base+'/streams').json()[0] == geo
    assert client.put(path,json=body).status_code == 409
    body = {'revision':saved['revision'],'offers':[draft_offer(101,38,removed=True),draft_offer(102,37),draft_offer(103,25)]}
    result = client.put(path,json=body).json()
    assert [(o['offer_id'],o['share']) for o in result['offers']] == [(102,50),(103,50)]


def test_cannot_edit_other_campaign_or_geo(client,campaign_body):
    c1 = create(client,campaign_body); c2 = create(client,campaign_body)
    geo, stream = client.get(f"/api/campaigns/{c1['id']}/streams").json()
    body = {'revision':stream['revision'],'offers':[draft_offer(101,100)]}
    assert client.put(f"/api/campaigns/{c2['id']}/streams/{stream['id']}/offers",json=body).status_code == 422
    body['revision'] = geo['revision']
    assert client.put(f"/api/campaigns/{c1['id']}/streams/{geo['id']}/offers",json=body).status_code == 422


@pytest.mark.parametrize('patch', [{'country':'ZZ'},{'name':'wrong_prefix'},{'offer_id':999},{'domain_id':999},{'name':'   '}])
def test_invalid_create_does_not_leave_campaign(client,campaign_body,patch):
    response = client.post('/api/campaigns',json=campaign_body|patch)
    assert response.status_code in (404,422)
    assert client.get('/api/campaigns').json() == []


def test_failed_stream_creation_cleans_only_new_campaign(client,campaign_body,monkeypatch):
    first = create(client,campaign_body)
    original = FakeTracker.request
    async def fail(self,method,path,data=None):
        if method == 'POST' and path == '/streams' and data['type'] == 'default':
            raise TrackerError('Simulated failure')
        return await original(self,method,path,data)
    monkeypatch.setattr(FakeTracker,'request',fail)
    response = client.post('/api/campaigns',json=campaign_body)
    assert response.status_code == 502
    assert 'удалена' in response.json()['detail']
    assert [c['id'] for c in client.get('/api/campaigns').json()] == [first['id']]


def test_failed_cleanup_reports_known_campaign(client,campaign_body,monkeypatch):
    original = FakeTracker.request
    async def fail(self,method,path,data=None):
        if method == 'DELETE' or (method == 'POST' and path == '/streams'):
            raise TrackerError('Simulated failure')
        return await original(self,method,path,data)
    monkeypatch.setattr(FakeTracker,'request',fail)
    response = client.post('/api/campaigns',json=campaign_body)
    assert response.status_code == 502
    assert 'очистка не подтверждена' in response.json()['detail']
    assert len(client.get('/api/campaigns').json()) == 1


def test_last_offer_and_unknown_offer_are_rejected(client,campaign_body):
    c = create(client,campaign_body)
    stream = client.get(f"/api/campaigns/{c['id']}/streams").json()[1]
    path = f"/api/campaigns/{c['id']}/streams/{stream['id']}/offers"
    for offers in [[draft_offer(101,100,removed=True)],[draft_offer(999,100)]]:
        assert client.put(path,json={'revision':stream['revision'],'offers':offers}).status_code == 422
    assert client.get(f"/api/campaigns/{c['id']}/streams").json()[1]['offers'][0]['share'] == 100


def test_config_never_contains_key_and_foreign_browser_write_blocked(client,campaign_body):
    assert 'key' not in str(client.get('/api/config').json()).lower()
    assert client.post('/api/campaigns',json=campaign_body,headers={'Origin':'https://untrusted.example'}).status_code == 403


def test_missing_api_key_is_rejected():
    with pytest.raises(TrackerError):
        KeitaroClient(Settings(_env_file=None, keitaro_api_key=''))


def test_readback_mismatch_is_not_reported_as_success(client,campaign_body,monkeypatch):
    c = create(client,campaign_body)
    stream = client.get(f"/api/campaigns/{c['id']}/streams").json()[1]
    original = FakeTracker.request
    async def ignore_put(self,method,path,data=None):
        if method == 'PUT':
            return {}
        return await original(self,method,path,data)
    monkeypatch.setattr(FakeTracker,'request',ignore_put)
    response = client.put(f"/api/campaigns/{c['id']}/streams/{stream['id']}/offers",json={'revision':stream['revision'],'offers':[draft_offer(101),draft_offer(102)]})
    assert response.status_code == 409
    assert client.get('/api/operations').json()[0]['status'] == 'error'


def test_created_campaign_is_read_back_before_success(client,campaign_body,monkeypatch):
    original = FakeTracker.request
    async def wrong_country(self,method,path,data=None):
        result = await original(self,method,path,data)
        if method == 'GET' and path.endswith('/streams'):
            result[0]['filters'][0]['payload'] = ['US']
        return result
    monkeypatch.setattr(FakeTracker,'request',wrong_country)
    response = client.post('/api/campaigns',json=campaign_body)
    assert response.status_code == 502
    assert client.get('/api/campaigns').json() == []
    assert client.get('/api/operations').json()[0]['status'] == 'error'


def test_prefix_without_name_is_rejected(client,campaign_body):
    response = client.post('/api/campaigns',json=campaign_body|{'name':'test_gaifullina_'})
    assert response.status_code == 422
    assert client.get('/api/campaigns').json() == []


def test_pagination_and_lowercase_country(client,campaign_body):
    first = create(client,campaign_body|{'country':'de'})
    second = create(client,campaign_body|{'name':'test_gaifullina_2'})
    assert client.get('/api/campaigns?limit=1').json()[0]['id'] == second['id']
    assert client.get('/api/campaigns?limit=1&offset=1').json()[0]['id'] == first['id']
    assert client.get(f"/api/campaigns/{first['id']}/streams").json()[0]['filters'][0]['payload'] == ['DE']


def test_api_config_contains_no_mode_or_secret(client):
    data=client.get('/api/config').json()
    assert set(data) == {'enabled','prefix','admin_url'}
    assert 'test-key' not in str(data)
