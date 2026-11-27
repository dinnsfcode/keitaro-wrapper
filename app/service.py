import hashlib
import json
from .keitaro import TrackerError
from .shares import redistribute

# ISO 3166-1 alpha-2; validating locally does not require extra API endpoints.
COUNTRIES = set('AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW'.split())


def rows(value):
    if isinstance(value, dict):
        value = value.get('data')
    if isinstance(value, list) and all(isinstance(item, dict) for item in value):
        return value
    raise TrackerError('Неожиданный формат списка в ответе Keitaro.')


def revision(stream):
    fields = {k: stream.get(k) for k in ('id', 'campaign_id', 'schema', 'type', 'state', 'position', 'offers', 'filters', 'action_type', 'action_payload')}
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


async def create_campaign(client, body, prefix):
    if body.country not in COUNTRIES:
        raise TrackerError('Укажите существующий двухбуквенный код страны, например DE или RU.', 422)
    if not body.name.startswith(prefix) or not body.name[len(prefix):].strip():
        raise TrackerError(f'Укажите название после префикса {prefix}', 422)
    await client.request('GET', f'/offers/{body.offer_id}')
    for path, value in [('/domains', body.domain_id), ('/groups?type=campaigns', body.group_id), ('/traffic_sources', body.traffic_source_id)]:
        if not any(int(item['id']) == value for item in rows(await client.request('GET', path))):
            raise TrackerError('Выбранная настройка больше не существует. Обновите справочники.', 422)
    campaign = await client.request('POST', '/campaigns', {
        'name': body.name, 'domain_id': body.domain_id, 'group_id': body.group_id,
        'traffic_source_id': body.traffic_source_id, 'type': 'position', 'state': 'active',
    })
    if not isinstance(campaign, dict) or not campaign.get('id'):
        raise TrackerError('Ответ создания не содержит ID. Проверьте журнал перед повтором: кампания могла создаться.')
    cid = campaign['id']
    try:
        await client.request('POST', '/streams', {
            'campaign_id': cid, 'name': f'Geo {body.country} → Google', 'type': 'regular',
            'position': 1, 'state': 'active', 'schema': 'redirect', 'action_type': 'http',
            'action_payload': 'https://google.com',
            'filters': [{'name': 'country', 'mode': 'accept', 'payload': [body.country]}],
        })
        await client.request('POST', '/streams', {
            'campaign_id': cid, 'name': 'Офферы', 'type': 'default', 'position': 2,
            'state': 'active', 'schema': 'landings',
            'offers': [{'offer_id': body.offer_id, 'share': 100, 'state': 'active'}],
        })
        saved = await client.request('GET', f'/campaigns/{cid}')
        streams = rows(await client.request('GET', f'/campaigns/{cid}/streams'))
        verify_created_campaign(saved, streams, body)
    except TrackerError as exc:
        try:
            await client.request('DELETE', f'/campaigns/{cid}')
        except TrackerError:
            raise TrackerError(f'Кампания #{cid} создана не полностью, автоматическая очистка не подтверждена. Проверьте её в Keitaro. {exc.message}') from exc
        raise TrackerError(f'Потоки создать не удалось. Незавершённая кампания #{cid} удалена. {exc.message}') from exc
    return saved


async def save_stream(client, cid, sid, body):
    stream = await client.request('GET', f'/streams/{sid}')
    if int(stream.get('campaign_id', -1)) != cid or stream.get('schema') != 'landings':
        raise TrackerError('Этот поток не принадлежит кампании или не является потоком офферов.', 422)
    if revision(stream) != body.revision:
        raise TrackerError('Поток изменился в Keitaro. Загрузите свежие данные и повторите правки.', 409)
    calculated = redistribute(body.offers)
    catalog = {int(o['id']) for o in rows(await client.request('GET', '/offers'))}
    if any(o['offer_id'] not in catalog for o in calculated if not o['removed']):
        raise TrackerError('Один из офферов отсутствует в каталоге.', 422)
    payload = [{'offer_id': o['offer_id'], 'share': o['share'], 'state': o['state']} for o in calculated if not o['removed']]
    # Only offers are patched. The geographic flow and all other settings are untouched.
    await client.request('PUT', f'/streams/{sid}', {'offers': payload})
    saved = await client.request('GET', f'/streams/{sid}')
    def normalized(items):
        return sorted((int(o['offer_id']), int(o['share']), o.get('state', 'active')) for o in items)
    if normalized(saved.get('offers', [])) != normalized(payload):
        raise TrackerError('После сохранения Keitaro вернул другой состав или доли. Обновите поток и проверьте журнал.', 409)
    return saved


def verify_created_campaign(campaign, streams, body):
    try:
        expected = {'name': body.name, 'domain_id': body.domain_id,
                    'group_id': body.group_id, 'traffic_source_id': body.traffic_source_id,
                    'type': 'position'}
        differences = {key: {'expected': value, 'actual': campaign.get(key)} for key, value in expected.items() if campaign.get(key) != value}
        if differences:
            raise TrackerError('Настройки кампании отличаются: ' + json.dumps(differences, ensure_ascii=False))
        if len(streams) != 2:
            raise ValueError('stream count')
        geo, offers = sorted(streams, key=lambda stream: int(stream['position']))
        if int(geo['position']) >= int(offers['position']):
            raise ValueError('stream order')
        if (geo.get('type'), geo.get('schema'), geo.get('action_type'), geo.get('action_payload')) != ('regular', 'redirect', 'http', 'https://google.com'):
            raise ValueError('geo action')
        country = next(f for f in geo.get('filters', []) if f.get('name') == 'country')
        if country.get('mode') != 'accept' or country.get('payload') != [body.country]:
            raise ValueError('geo filter')
        if offers.get('type') != 'default' or offers.get('schema') != 'landings':
            raise ValueError('default stream')
        assigned = offers.get('offers', [])
        if len(assigned) != 1 or int(assigned[0]['offer_id']) != body.offer_id or int(assigned[0]['share']) != 100 or assigned[0].get('state') != 'active':
            raise ValueError('offer assignment')
    except (AttributeError, KeyError, TypeError, ValueError, StopIteration) as exc:
        raise TrackerError('Сохранённые настройки кампании не совпали с запросом.') from exc
