"""Explicit integration check against the configured Keitaro instance."""
import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.keitaro import KeitaroClient
from app.schemas import CreateCampaign, DraftOffer, SaveDraft
from app.service import create_campaign, revision, rows, save_stream


async def check(args):
    settings = get_settings()
    client = KeitaroClient(settings)
    catalogs = {}
    for name, path in [('offers','/offers'),('domains','/domains'),('groups','/groups?type=campaigns'),('traffic_sources','/traffic_sources')]:
        catalogs[name] = rows(await client.request('GET',path))
    report = {'checked_at':datetime.now(timezone.utc).isoformat(),'catalog_counts':{key:len(value) for key,value in catalogs.items()},'checks':[]}
    if not args.write:
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return
    def preferred(name, id):
        available = catalogs[name]
        if not available:
            raise ValueError(f'Пустой справочник: {name}')
        return int(next((row['id'] for row in available if int(row['id']) == id),available[0]['id']))
    offers = [int(row['id']) for row in catalogs['offers'] if row.get('state','active') == 'active'][:4]
    if len(offers) < 4:
        raise ValueError('Для проверки нужны четыре активных оффера.')
    body = CreateCampaign(name=args.campaign_name,country='DE',offer_id=offers[0],domain_id=preferred('domains',1813),group_id=preferred('groups',10332),traffic_source_id=preferred('traffic_sources',836))
    campaign = await create_campaign(client,body,settings.campaign_prefix)
    cid = int(campaign['id'])
    report['campaign_id'] = cid
    report['campaign_name'] = body.name
    print(f'Создана кампания #{cid}: {body.name}', flush=True)
    streams = rows(await client.request('GET',f'/campaigns/{cid}/streams'))
    geo = next(stream for stream in streams if stream['schema'] == 'redirect')
    stream = next(stream for stream in streams if stream['schema'] == 'landings')
    report['checks'].append('campaign_and_two_streams')
    async def save(offers, expected, name):
        nonlocal stream
        result = await save_stream(client,cid,int(stream['id']),SaveDraft(revision=revision(stream),offers=offers))
        observed = {int(row['offer_id']):int(row['share']) for row in result['offers']}
        if observed != expected:
            raise ValueError(f'{name}: доли не совпали: {observed}')
        stream = result
        report['checks'].append(name)
    try:
        await save([DraftOffer(offer_id=id,share=0) for id in offers], dict.fromkeys(offers,25), 'add_offers_25_25_25_25')
        await save([DraftOffer(offer_id=id,share=25,pinned=i==0,removed=i==3) for i,id in enumerate(offers)], {offers[0]:25,offers[1]:38,offers[2]:37}, 'remove_with_pin_25_38_37')
        await save([DraftOffer(offer_id=id,share=25,pinned=i==0,removed=i>=2) for i,id in enumerate(offers)], {offers[0]:25,offers[1]:75}, 'remove_two_25_75')
        await save([DraftOffer(offer_id=id,share=25,pinned=i==0) for i,id in enumerate(offers)], dict.fromkeys(offers,25), 'restore_offers')
        await save([DraftOffer(offer_id=offers[0],share=100)], {offers[0]:100}, 'restore_original_offer')
        unchanged = await client.request('GET',f"/streams/{geo['id']}")
        if revision(unchanged) != revision(geo):
            raise ValueError('Изменился географический поток.')
        report['checks'].append('geo_stream_unchanged')
    except Exception:
        print(f'Проверка остановлена. Кампания #{cid} оставлена для проверки в админке.',file=sys.stderr)
        raise
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write',action='store_true',help='Создать одну кампанию и проверить редактирование только её офферов.')
    parser.add_argument('--campaign-name',help='Название новой кампании с настроенным префиксом.')
    parser.add_argument('--report',type=Path,default=Path('reports/live-check.json'))
    args = parser.parse_args()
    if args.write and not args.campaign_name:
        parser.error('--write требует --campaign-name')
    asyncio.run(check(args))
