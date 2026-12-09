from generator import config
from generator.merchants import build_merchants


def test_merchant_count_and_unique_ids(merchants):
    assert len(merchants) == config.N_MERCHANTS
    assert merchants["merchant_id"].is_unique
    assert merchants["merchant_name"].is_unique


def test_every_sector_and_currency_is_represented(merchants):
    assert set(merchants["sector"]) == set(config.SECTORS)
    assert set(merchants["home_currency"]) == set(config.CURRENCIES)


def test_volume_shares_sum_to_one(merchants):
    assert abs(merchants["volume_share"].sum() - 1) < 1e-4
    assert (merchants["volume_share"] > 0).all()


def test_same_seed_gives_same_merchants():
    assert build_merchants(1).equals(build_merchants(1))


def test_different_seed_gives_different_merchants():
    assert not build_merchants(1).equals(build_merchants(2))
