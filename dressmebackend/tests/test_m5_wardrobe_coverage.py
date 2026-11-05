"""M5 couverture: comportement independant des scores Siamese et du catalogue."""
from types import SimpleNamespace

from app.contracts.gap import GapAnalysis
from app.modules.gaps.coverage import inspect_wardrobe_coverage


def item(family, category, subcategory=None):
    return SimpleNamespace(family=family, category=category, subcategory=subcategory)


def codes(rows):
    return {x["code"] for x in inspect_wardrobe_coverage(rows)}


def test_only_shorts_reports_long_pants_absent():
    closet = [item("garment", "top"), item("garment", "shorts"), item("footwear", "casual_shoes")]
    assert codes(closet) == {"no_long_pants"}


def test_adding_jeans_resolves_coverage_without_changing_any_m3_rule():
    closet = [item("garment", "top"), item("garment", "shorts"), item("footwear", "shoes")]
    closet.append(item("garment", "jeans"))
    assert inspect_wardrobe_coverage(closet) == []


def test_subcategory_short_takes_priority_over_generic_pants():
    closet = [item("garment", "top"), item("garment", "pants", "shorts"), item("footwear", "shoes")]
    assert codes(closet) == {"no_long_pants"}


def test_no_bottom_or_shoes_is_reported_without_shop_items():
    notices = inspect_wardrobe_coverage([item("garment", "tshirt")])
    assert {n["code"] for n in notices} == {"no_bottom", "no_shoes"}
    assert all(set(n) == {"code", "shop_category", "title", "description"} for n in notices)


def test_only_dresses_do_not_trigger_universal_top_bottom_obligation():
    assert inspect_wardrobe_coverage([item("garment", "dress"), item("footwear", "heels")]) == []


def test_no_shoes_or_top_if_empty_closet_or_unknown_category():
    assert inspect_wardrobe_coverage([]) == []
    assert inspect_wardrobe_coverage([item("unknown", "unknown")]) == []


def test_existing_contract_supports_missing_coverage_field():
    from datetime import datetime, timezone
    d = GapAnalysis(user_id="test", generated_at=datetime.now(timezone.utc),
                    compat_threshold=.5, min_partners=1, compat_model_version="m3-test",
                    n_items_checked=0, gaps=[])
    assert d.wardrobe_coverage == []
    d.wardrobe_coverage = inspect_wardrobe_coverage([
        item("garment", "top"), item("garment", "shorts"), item("footwear", "sneakers")])
    assert d.wardrobe_coverage[0].code == "no_long_pants"
