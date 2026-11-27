import asyncio
import httpx
import pytest
from app.config import Settings
from app.keitaro import KeitaroClient, TrackerError


def client(handler):
    return KeitaroClient(Settings(_env_file=None, keitaro_api_key='private-test-key', keitaro_base_url='https://tracker.invalid/admin_api/v1'), transport=httpx.MockTransport(handler))


@pytest.mark.parametrize('status', [301, 401, 403, 404, 409, 422, 429, 500])
def test_http_errors_are_sanitized_without_retries(status):
    calls = []
    def response(request):
        calls.append(request)
        return httpx.Response(status, headers={'Location':'https://elsewhere.invalid/'}, json={'error':'private-test-key'})
    with pytest.raises(TrackerError) as error:
        asyncio.run(client(response).request('POST','/campaigns',{'name':'test_gaifullina_1'}))
    assert 'private-test-key' not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize('error', [httpx.ReadTimeout('private-test-key'),httpx.ConnectError('private-test-key')])
def test_network_errors_have_safe_message(error):
    calls = []
    def response(request):
        calls.append(request)
        raise error
    with pytest.raises(TrackerError) as captured:
        asyncio.run(client(response).request('POST','/campaigns',{'name':'test_gaifullina_1'}))
    assert 'private-test-key' not in str(captured.value)
    assert len(calls) == 1


@pytest.mark.parametrize('response', [httpx.Response(200,text='<html>error</html>'),httpx.Response(200)])
def test_unreadable_responses_are_not_success(response):
    with pytest.raises(TrackerError):
        asyncio.run(client(lambda request: response).request('GET','/campaigns'))


def test_delete_accepts_no_content():
    assert asyncio.run(client(lambda request: httpx.Response(204)).request('DELETE','/campaigns/1')) is None


def test_key_is_secret_in_settings_and_only_sent_to_configured_host():
    settings = Settings(_env_file=None,keitaro_api_key='private-test-key')
    assert 'private-test-key' not in repr(settings)
    def response(request):
        assert request.url == 'https://tracker.invalid/admin_api/v1/streams'
        assert request.headers['Api-Key'] == 'private-test-key'
        assert request.method == 'POST'
        assert request.content == b'{"campaign_id":1}'
        return httpx.Response(200,json={'id':2})
    assert asyncio.run(client(response).request('POST','/streams',{'campaign_id':1})) == {'id':2}
