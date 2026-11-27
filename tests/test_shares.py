import pytest
from app.schemas import DraftOffer
from app.shares import redistribute, ShareError


def offer(id, share=0, **kwargs):
    return DraftOffer(offer_id=id, share=share, **kwargs)


def test_rounding_has_no_lost_percent():
    assert [o['share'] for o in redistribute([offer(1),offer(2),offer(3)])] == [34,33,33]


def test_removals_are_zero_and_do_not_reserve_traffic():
    result = redistribute([offer(1,25),offer(2,25),offer(3,25,removed=True),offer(4,25,removed=True)])
    assert [o['share'] for o in result] == [50,50,0,0]


def test_pinned_25_leaves_75_for_two():
    result = redistribute([offer(1),offer(2),offer(3,25,pinned=True)])
    assert [o['share'] for o in result] == [38,37,25]


def test_disabled_offers_do_not_receive_traffic():
    assert [o['share'] for o in redistribute([offer(1,50),offer(2,50,state='disabled')])] == [100,0]


@pytest.mark.parametrize('offers', [
    [offer(1,100,removed=True)],
    [offer(1),offer(1)],
    [offer(1,60,pinned=True),offer(2,60,pinned=True)],
    [offer(1,100,pinned=True),offer(2)],
    [offer(1,20,pinned=True)],
    [offer(1,0,pinned=True),offer(2)],
])
def test_invalid_distribution_is_rejected(offers):
    with pytest.raises(ShareError):
        redistribute(offers)


def test_many_sizes_always_total_100():
    for count in range(1,101):
        result = redistribute([offer(i+1) for i in range(count)])
        assert sum(o['share'] for o in result) == 100
        assert max(o['share'] for o in result) - min(o['share'] for o in result) <= 1
