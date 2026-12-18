import sys
from pathlib import Path

from puffer_bench.categories import Category, assign_tiers_by_mass
from puffer_bench.rules import TIER_RANK

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from build_tiers import krillion_tiers, merge_extra, short_aliases, use_krillion_tiers  # noqa: E402
from puffer_bench.categories import assign_tiers_by_rating  # noqa: E402


def cat(kind="open"):
    return Category("x", "Name an x", kind, {"Dog": [], "Cat": ["Kitty"], "Okapi": []},
                    krillion="Okapi")


def test_mass_tiers_ignore_long_tail():
    c = Category("x", "p", "open", {a: [] for a in "ABCDEFGHIJ"})
    views = {"A": 1000, "B": 900, "C": 100, "D": 50, **{k: 1 for k in "EFGHIJ"}}
    assign_tiers_by_mass(c, views, power=1.0)
    assert c.tiers["A"] == "plankton" and c.tiers["J"] == "deepcut"
    before = dict(c.tiers)
    # 500 obscure answers do not change the head
    c2 = Category("x", "p", "open", {**{a: [] for a in "ABCDEFGHIJ"}, **{f"z{i}": [] for i in range(500)}})
    assign_tiers_by_mass(c2, {**views, **{f"z{i}": 0 for i in range(500)}}, power=1.0)
    assert all(c2.tiers[a] == before[a] for a in "ABCD")


def test_merge_adds_new_answers_and_aliases():
    c = cat()
    extra = {"items": [{"answer": "Cat", "aliases": ["House cat", "Dog"]},
                       {"answer": "Saola", "aliases": ["Pseudoryx"]}]}
    assert merge_extra(c, extra) == 1
    assert c.answers["Saola"] == ["Pseudoryx"]
    assert "House cat" in c.answers["Cat"]
    assert "Dog" not in c.answers["Cat"]          # alias owned by another answer is skipped


def test_shared_alias_does_not_merge_two_animals():
    c = Category("m", "Name a mammal", "open", {"Dog": []})
    merge_extra(c, {"items": [{"answer": "Sun bear", "aliases": ["honey bear"]},
                              {"answer": "Kinkajou", "aliases": ["honey bear", "potto"]},
                              {"answer": "Potto", "aliases": ["kinkajou"]}]})
    assert {"Sun bear", "Kinkajou", "Potto"} <= set(c.answers)
    assert c.validator.check("potto").canonical == "Potto"      # a main name beats an alias


def test_closed_category_gets_no_new_answers():
    c = cat("closed")
    merge_extra(c, {"items": [{"answer": "Saola", "aliases": []}]})
    assert "Saola" not in c.answers


def test_rating_tiers_and_short_alias():
    c = Category("t", "Name a tree", "open", {"Oak": [], "Katsura tree": [], "Ginkgo": []}, too_clever=["Ginkgo"])
    short_aliases(c)
    assert c.validator.check("Katsura").canonical == "Katsura tree"
    assign_tiers_by_rating(c, {"Oak": 90, "Katsura tree": 1, "Ginkgo": 20})
    assert c.tiers == {"Oak": "plankton", "Katsura tree": "deepcut", "Ginkgo": "tooclever"}


def test_too_clever_ranks_with_plankton():
    assert TIER_RANK["tooclever"] == TIER_RANK["plankton"] < TIER_RANK["schooler"]


def test_common_word_aliases_are_dropped():
    from wordfreq import zipf_frequency as z
    c = Category("f", "Name a fish", "open", {"Salmon": []})
    merge_extra(c, {"items": [{"answer": "Dolphinfish", "aliases": ["dolphin", "mahimahi"]}]}, z)
    assert c.validator.check("mahimahi").canonical == "Dolphinfish"
    assert c.validator.check("dolphin").canonical is None
    t = Category("t", "Name a tree", "open", {"Tulip tree": [], "Katsura tree": []})
    short_aliases(t, z)
    assert t.validator.check("katsura").canonical == "Katsura tree"
    assert t.validator.check("tulip").canonical is None


def test_krillion_sheet_tiers_win_over_rating():
    c = cat()
    sheet = {"items": [{"answer": "Cat (house)", "aliases": ["Kitty"], "tier": "rare"},
                       {"answer": "Okapi", "aliases": [], "tier": "deepcut"},
                       {"answer": "Aye-aye", "aliases": [], "tier": "deepcut"}]}
    merge_extra(c, sheet, grow_closed=True)
    assign_tiers_by_rating(c, {"Dog": 95, "Cat": 90, "Okapi": 1, "Aye-aye": 1})
    kt = krillion_tiers(c, sheet)
    assert kt["Cat"] == "rare" and "Dog" not in kt     # matched through the alias
    use_krillion_tiers(c, kt)
    assert c.tiers["Cat"] == "rare"                     # Krillion beats our rating (90 -> plankton)
    assert c.tiers["Dog"] == "plankton"                 # not on the sheet: our rating stays
    assert c.tiers["Okapi"] == "krillion"               # hand-set tier stays


def test_official_sheet_can_grow_a_closed_list():
    c = cat("closed")
    merge_extra(c, {"items": [{"answer": "Aye-aye", "aliases": [], "tier": "deepcut"}]}, grow_closed=True)
    assert "Aye-aye" in c.answers
