import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session
from .config import get_settings
from .db import Operation, get_db
from .keitaro import TrackerError, KeitaroClient
from .schemas import CreateCampaign, Draft, SaveDraft
from .service import create_campaign, revision, rows, save_stream
from .shares import ShareError, redistribute

STATIC = Path(__file__).parent / 'static'


@asynccontextmanager
async def lifespan(app):
    # One process for this small local application. Guards read/check/write sequences.
    app.state.mutation_lock = asyncio.Lock()
    yield


app = FastAPI(title='Keitaro', lifespan=lifespan)
app.mount('/static', StaticFiles(directory=STATIC), name='static')


@app.exception_handler(TrackerError)
async def tracker_error(request, error):
    return JSONResponse({'detail': error.message}, status_code=error.status)


@app.exception_handler(ShareError)
async def share_error(request, error):
    return JSONResponse({'detail': str(error)}, status_code=422)


@app.middleware('http')
async def local_origin_guard(request: Request, call_next):
    # No CORS: only this local UI can send browser mutations.
    origin = request.headers.get('origin')
    if request.method in ('POST', 'PUT', 'DELETE', 'PATCH') and origin and origin.rstrip('/') != str(request.base_url).rstrip('/'):
        return JSONResponse({'detail': 'Запрос с другого сайта запрещён.'}, status_code=403)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    if request.url.path.startswith('/api'):
        response.headers['Cache-Control'] = 'no-store'
    return response


def tracker():
    return KeitaroClient(get_settings())


def audit(db, action, cid, status, detail=''):
    db.add(Operation(action=action, campaign_id=cid, status=status, detail=detail[:500]))
    db.commit()


@app.get('/')
def index():
    return FileResponse(STATIC / 'index.html')


@app.get('/api/config')
def config():
    settings = get_settings()
    return {'enabled': bool(settings.keitaro_api_key.get_secret_value()), 'prefix': settings.campaign_prefix, 'admin_url': settings.keitaro_admin_url}


@app.get('/api/catalogs')
async def catalogs(client=Depends(tracker)):
    result = {}
    for name, path in [('offers', '/offers'), ('domains', '/domains'), ('groups', '/groups?type=campaigns'), ('traffic_sources', '/traffic_sources')]:
        result[name] = rows(await client.request('GET', path))
    return result


@app.get('/api/campaigns')
async def campaigns(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), client=Depends(tracker)):
    return rows(await client.request('GET', f'/campaigns?offset={offset}&limit={limit}'))


@app.post('/api/campaigns', status_code=201)
async def create(body: CreateCampaign, request: Request, db: Session = Depends(get_db), client=Depends(tracker)):
    async with request.app.state.mutation_lock:
        try:
            result = await create_campaign(client, body, get_settings().campaign_prefix)
        except TrackerError as exc:
            audit(db, 'create_campaign', None, 'error', exc.message)
            raise
        audit(db, 'create_campaign', result['id'], 'success', 'Созданы кампания и два потока.')
        return result


@app.get('/api/campaigns/{cid}')
async def campaign(cid: int, client=Depends(tracker)):
    return await client.request('GET', f'/campaigns/{cid}')


@app.get('/api/campaigns/{cid}/streams')
async def streams(cid: int, client=Depends(tracker)):
    data = rows(await client.request('GET', f'/campaigns/{cid}/streams'))
    return [s | {'revision': revision(s)} for s in data]


@app.post('/api/draft/calculate')
def calculate(body: Draft):
    # Local arithmetic only: this route has no tracker dependency.
    return {'offers': redistribute(body.offers)}


@app.put('/api/campaigns/{cid}/streams/{sid}/offers')
async def save(cid: int, sid: int, body: SaveDraft, request: Request, db: Session = Depends(get_db), client=Depends(tracker)):
    async with request.app.state.mutation_lock:
        try:
            result = await save_stream(client, cid, sid, body)
        except (TrackerError, ShareError) as exc:
            audit(db, 'save_offers', cid, 'error', str(exc))
            raise
        audit(db, 'save_offers', cid, 'success', f'Обновлены офферы потока #{sid}.')
        return result | {'revision': revision(result)}


@app.get('/api/operations')
def operations(db: Session = Depends(get_db)):
    return [{'id': o.id, 'created_at': o.created_at.isoformat(), 'action': o.action, 'campaign_id': o.campaign_id, 'status': o.status, 'detail': o.detail} for o in db.scalars(select(Operation).order_by(Operation.id.desc()).limit(20))]
