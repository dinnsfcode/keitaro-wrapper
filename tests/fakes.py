import copy
from sqlalchemy import JSON, String, select
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base
from app.keitaro import TrackerError


class FakeObject(Base):
    __tablename__ = 'fake_objects'
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    payload: Mapped[dict] = mapped_column(JSON)


CATALOG = {
    'offers': [
        {'id': 101, 'name': 'тест1', 'state': 'active'},
        {'id': 102, 'name': 'тест2', 'state': 'active'},
        {'id': 103, 'name': 'тест3', 'state': 'active'},
        {'id': 104, 'name': 'тест4', 'state': 'active'},
        {'id': 105, 'name': 'тест5', 'state': 'active'},
    ],
    'domains': [{'id': 1813, 'name': 'test.local'}],
    'groups': [{'id': 10332, 'name': 'FORTESTS'}],
    'traffic_sources': [{'id': 836, 'name': 'FORTESTS'}],
}


class FakeTracker:
    def __init__(self, db):
        self.db = db

    async def request(self, method, path, data=None):
        from urllib.parse import urlsplit, parse_qs
        url = urlsplit(path)
        parts = url.path.strip('/').split('/')
        kind = parts[0]
        if kind in CATALOG:
            rows = copy.deepcopy(CATALOG[kind])
            if len(parts) == 2:
                result = next((r for r in rows if r['id'] == int(parts[1])), None)
                if result is None:
                    raise TrackerError('Оффер не найден.', 404)
                return result
            return rows
        if kind not in ('campaigns', 'streams'):
            raise TrackerError('Тестовый API: неизвестный путь.', 404)
        if method == 'POST' and len(parts) == 1:
            if kind == 'campaigns':
                assert 'rotation_type' not in data
                assert data.get('type') == 'position'
            row = FakeObject(kind=kind, payload=copy.deepcopy(data))
            self.db.add(row)
            self.db.flush()
            payload = copy.deepcopy(data) | {'id': row.id}
            if kind == 'campaigns':
                payload |= {'alias': f'demo{row.id}', 'state': 'active'}
            row.payload = payload
            self.db.commit()
            return copy.deepcopy(payload)
        if len(parts) == 1:
            rows = self.db.scalars(select(FakeObject).where(FakeObject.kind == kind).order_by(FakeObject.id.desc())).all()
            query = parse_qs(url.query)
            offset, limit = int(query.get('offset', [0])[0]), int(query.get('limit', [100])[0])
            return [copy.deepcopy(r.payload) for r in rows[offset:offset + limit]]
        row = self.db.get(FakeObject, int(parts[1]))
        if not row or row.kind != kind:
            raise TrackerError('Объект не найден.', 404)
        if len(parts) == 3 and parts[2] == 'streams':
            rows = self.db.scalars(select(FakeObject).where(FakeObject.kind == 'streams')).all()
            return sorted([copy.deepcopy(r.payload) for r in rows if r.payload['campaign_id'] == row.id], key=lambda s: s.get('position', 0))
        if method == 'GET':
            return copy.deepcopy(row.payload)
        if method == 'PUT':
            row.payload = copy.deepcopy(row.payload) | copy.deepcopy(data)
            self.db.commit()
            return copy.deepcopy(row.payload)
        if method == 'DELETE':
            if kind == 'campaigns':
                for stream in self.db.scalars(select(FakeObject).where(FakeObject.kind == 'streams')).all():
                    if stream.payload['campaign_id'] == row.id:
                        self.db.delete(stream)
            self.db.delete(row)
            self.db.commit()
            return None
        raise TrackerError('Операция не поддерживается.', 400)

