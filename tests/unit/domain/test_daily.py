from datetime import date, timedelta

from torque.domain.daily import MAX_SEED, daily_seed


def test_daily_seed_is_stable() -> None:
    # pinned: everyone on every version must race the same track on the same day
    assert daily_seed(date(2026, 12, 13)) == daily_seed(date(2026, 12, 13))
    assert daily_seed(date(2026, 12, 13)) == 24842


def test_daily_seeds_are_in_range_and_vary() -> None:
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(365)]
    seeds = [daily_seed(d) for d in days]
    assert all(1 <= s <= MAX_SEED for s in seeds)
    assert len(set(seeds)) > 360
