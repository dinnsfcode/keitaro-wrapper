"""Browser checks with an isolated database and no external HTTP transport.
Run only for local UI verification: uvicorn tests.preview:app --port 8002.
"""
import json
import httpx
from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.config import Settings
from app.db import Base, get_db
from app.main import app, tracker
import app.main as main
from app.keitaro import KeitaroClient, TrackerError
from tests.fakes import FakeTracker

engine = create_engine('sqlite://', connect_args={'check_same_thread':False}, poolclass=StaticPool)
Base.metadata.create_all(engine)
sessions = sessionmaker(engine, expire_on_commit=False)
settings = Settings(_env_file=None, keitaro_api_key='browser-fixture', keitaro_base_url='https://tracker.invalid/admin_api/v1')
main.get_settings = lambda: settings


def db():
    with sessions() as session:
        yield session


def local_tracker(session=Depends(get_db)):
    fake=FakeTracker(session)
    async def respond(request):
        assert request.url.host == 'tracker.invalid'
        path=request.url.path.removeprefix('/admin_api/v1')
        if request.url.query:
            path += '?' + request.url.query.decode()
        try:
            result=await fake.request(request.method,path,json.loads(request.content) if request.content else None)
            return httpx.Response(200,json=result) if result is not None else httpx.Response(204)
        except TrackerError as error:
            return httpx.Response(error.status,json={'detail':error.message})
    return KeitaroClient(settings,transport=httpx.MockTransport(respond))


app.dependency_overrides[get_db] = db
app.dependency_overrides[tracker] = local_tracker
