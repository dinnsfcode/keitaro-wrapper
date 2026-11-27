from .schemas import DraftOffer


class ShareError(ValueError):
    pass


def redistribute(offers: list[DraftOffer]) -> list[dict]:
    """Pinned active shares stay fixed; divide the remainder in list order."""
    if len({o.offer_id for o in offers}) != len(offers):
        raise ShareError('Один оффер нельзя добавить дважды.')
    active = [o for o in offers if not o.removed and o.state == 'active']
    if not active:
        raise ShareError('Нужен хотя бы один активный оффер.')
    fixed = sum(o.share for o in active if o.pinned)
    free = [o for o in active if not o.pinned]
    if fixed > 100:
        raise ShareError('Закреплённые доли превышают 100%.')
    if not free and fixed != 100:
        raise ShareError('Снимите закрепление хотя бы с одного оффера: сумма должна быть 100%.')
    if free and 100 - fixed < len(free):
        raise ShareError('Не хватает процентов: освободите долю или снимите закрепление (минимум 1% на оффер).')
    if any(o.pinned and o.share == 0 for o in active):
        raise ShareError('Нельзя закрепить активный оффер с долей 0%.')
    base, extra = divmod(100 - fixed, len(free)) if free else (0, 0)
    shares = {o.offer_id: base + (i < extra) for i, o in enumerate(free)}
    return [o.model_dump() | {'share': 0 if o.removed or o.state != 'active' else o.share if o.pinned else shares[o.offer_id]} for o in offers]
