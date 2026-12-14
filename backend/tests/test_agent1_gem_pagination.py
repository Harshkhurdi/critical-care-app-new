"""Unit tests for Agent 1 GeM regional pagination encoding ceiling and backward compatibility."""

from datetime import date, timedelta

import pytest

from critical_app.adapters import gem
from critical_app.adapters.types import PageSpec


def test_encode_decode_regional_page_number_roundtrip_and_high_bounds():
    cases = [
        (1, 0, 1),
        (1, 4, 91),
        (1, 0, 100),
        (1, 0, 500),
        (1, 9, 500),
        (100, 0, 1),
        (100, 4, 100),
        (100, 4, 500),
        (500, 0, 1),
        (500, 4, 100),
        (500, 4, 500),
        (500, 9, 999),
        (2000, 99, 9999),
    ]
    seen = set()
    for ordinal, window, index in cases:
        encoded = gem.encode_regional_page_number(ordinal, window, index)
        assert encoded >= gem.REGIONAL_ORDINAL_STRIDE
        assert encoded <= gem.MAX_PG_INT32
        assert encoded not in seen
        seen.add(encoded)
        assert gem.decode_regional_page_number(encoded) == (ordinal, window, index)


def test_no_collisions_across_550_queries_multiple_windows_and_ordinals():
    numbers = set()
    for index in range(1, 551):
        for window in (0, 1, 2, 3, 4):
            for ordinal in (1, 2, 100, 500):
                num = gem.encode_regional_page_number(ordinal, window, index)
                assert num not in numbers, f"Collision at {(ordinal, window, index)} -> {num}"
                numbers.add(num)
    assert len(numbers) == 550 * 5 * 4


def test_backward_compatible_decoding_of_legacy_checkpoints():
    # Legacy formula: 1000 * ordinal + 100 * window + index (ordinal 1..999, window 0..9, index 1..99)
    legacy_cases = [
        (1001, (1, 0, 1)),
        (1101, (1, 1, 1)),
        (1491, (1, 4, 91)),
        (25121, (25, 1, 21)),
        (100099, (100, 0, 99)),
        (500499, (500, 4, 99)),
        (999999, (999, 9, 99)),
    ]
    for page_num, expected in legacy_cases:
        assert gem.legacy_regional_page_number(*expected) == page_num
        assert gem.decode_regional_page_number(page_num) == expected

    # Out-of-legacy-range tuples cannot be represented in legacy space
    assert gem.legacy_regional_page_number(1, 0, 100) is None
    assert gem.legacy_regional_page_number(1, 0, 500) is None
    assert gem.legacy_regional_page_number(1, 10, 1) is None
    assert gem.legacy_regional_page_number(1000, 0, 1) is None

    # Invalid numbers rejected
    for bad in (-1, 0, 1, 999, 1000, 1100, 1_000_000, 1_010_000, gem.MAX_PG_INT32 + 1):
        with pytest.raises(ValueError):
            gem.decode_regional_page_number(bad)


def test_regional_position_accepts_both_new_and_legacy_checkpoints():
    adapter = gem.GeMAdapter()
    start = date(2026, 11, 25)
    plans = adapter.plan_comprehensive(start)

    first = plans[0]
    assert first.number == gem.encode_regional_page_number(1, 0, 1)
    assert adapter.accepts_page(first)
    assert adapter.regional_position(first) == (
        gem.REGIONAL_QUERIES[0],
        0,
        start,
        start + timedelta(days=29),
        1,
    )

    # Legacy persisted checkpoint number (1001) is still accepted and decoded accurately
    legacy_first = PageSpec(first.key, 1001, first.url)
    assert adapter.accepts_page(legacy_first)
    assert adapter.regional_position(legacy_first) == (
        gem.REGIONAL_QUERIES[0],
        0,
        start,
        start + timedelta(days=29),
        1,
    )

    # Legacy multi-window checkpoint (samba is index 3, window 2, ordinal 25 -> 25203)
    samba_index, samba_query = gem.REGIONAL_BY_KEY["samba"]
    assert samba_index == 3
    w2_start = start + timedelta(days=7)
    w2_end = w2_start + timedelta(days=6)
    new_samba = adapter.regional_page(samba_query, 2, w2_start, w2_end, 25)
    assert new_samba.number == gem.encode_regional_page_number(25, 2, 3)
    legacy_samba = PageSpec(new_samba.key, 25203, new_samba.url)
    assert adapter.accepts_page(new_samba)
    assert adapter.accepts_page(legacy_samba)
    assert adapter.regional_position(legacy_samba) == (samba_query, 2, w2_start, w2_end, 25)

    # Tampered page numbers (neither new nor matching legacy) remain strictly rejected
    for wrong_num in (first.number + 1, first.number - 1, 1002, 2001):
        tampered = PageSpec(first.key, wrong_num, first.url)
        assert not adapter.accepts_page(tampered)
        assert adapter.regional_position(tampered) is None


def test_gem_adapter_supports_500_plus_regional_queries(monkeypatch):
    synthetic_queries = tuple(
        gem.RegionalQuery(f"synthetic-q-{i}", "category", f"cat_{i}", windows=(3, 4, 7))
        for i in range(1, 521)
    )
    synthetic_by_key = {q.key: (idx, q) for idx, q in enumerate(synthetic_queries, 1)}
    monkeypatch.setattr(gem, "REGIONAL_QUERIES", synthetic_queries)
    monkeypatch.setattr(gem, "REGIONAL_BY_KEY", synthetic_by_key)

    adapter = gem.GeMAdapter()
    start = date(2026, 12, 1)
    plans = adapter.plan_comprehensive(start)
    assert len(plans) == 520 * 3
    assert len({p.key for p in plans}) == len(plans)
    assert len({p.number for p in plans}) == len(plans)

    # Verify index=100 and index=500 with ordinal=100 and ordinal=500
    for idx in (100, 500):
        q = synthetic_queries[idx - 1]
        for ordinal in (1, 100, 500):
            page = adapter.regional_page(q, 2, start + timedelta(days=7), start + timedelta(days=13), ordinal)
            assert gem.decode_regional_page_number(page.number) == (ordinal, 2, idx)
            assert adapter.accepts_page(page)
            assert adapter.regional_position(page) == (
                q,
                2,
                start + timedelta(days=7),
                start + timedelta(days=13),
                ordinal,
            )
            # Legacy numbers do not exist for index >= 100
            forged_legacy = PageSpec(page.key, 1000 * ordinal + 100 * 2 + idx, page.url)
            assert not adapter.accepts_page(forged_legacy)
