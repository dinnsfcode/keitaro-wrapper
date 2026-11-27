import json
import httpx
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.config import Settings, get_settings
from app.db import Base, get_db
from app.main import app, tracker
from tests.fakes import FakeTracker
from app.keitaro import KeitaroClient, TrackerError


@pytest.fixture(autouse=True)
def forbid_remote_requests(monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError('Tests must never call an external API')
    monkeypatch.setattr(httpx.AsyncHTTPTransport, 'handle_async_request', forbidden)


@pytest.fixture
def client(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    def db():
        with factory() as session:
            yield session
    app.dependency_overrides[get_db] = db
    settings = Settings(_env_file=None, keitaro_api_key='test-key', keitaro_base_url='https://tracker.invalid/admin_api/v1')
    def fake_tracker(db_session=Depends(get_db)):
        fake = FakeTracker(db_session)
        async def respond(request):
            assert request.url.host == 'tracker.invalid'
            assert request.headers['Api-Key'] == 'test-key'
            assert request.url.path.startswith('/admin_api/v1/')
            path = request.url.path.removeprefix('/admin_api/v1')
            if request.url.query:
                path += '?' + request.url.query.decode()
            body = json.loads(request.content) if request.content else None
            try:
                result = await fake.request(request.method, path, body)
                return httpx.Response(200, json=result) if result is not None else httpx.Response(204)
            except TrackerError as error:
                return httpx.Response(error.status, json={'detail': error.message})
        return KeitaroClient(settings, transport=httpx.MockTransport(respond))
    app.dependency_overrides[tracker] = fake_tracker
    monkeypatch.setattr('app.main.get_settings', lambda: settings)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def campaign_body():
    return {'name': 'test_gaifullina_test', 'country': 'DE', 'offer_id': 101, 'domain_id': 1813, 'group_id': 10332, 'traffic_source_id': 836}
