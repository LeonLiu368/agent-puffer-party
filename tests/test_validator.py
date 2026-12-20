from puffer_bench.validator import Validator, edit_distance, normalize

V = Validator({
    "Pufferfish": ["Puffer", "Blowfish"],
    "Sea monkey": [],
    "Threebanded Sheephead": ["sea donkey"],
    "C": [], "C++": ["C plus plus"], "C#": ["C sharp"],
    "Cote d'Ivoire": ["Ivory Coast"],
})


def test_normalize():
    assert normalize("  The Pufferfish! ") == "pufferfish"
    assert normalize("Côte d’Ivoire") == "cote divoire"
    assert normalize("C++") == "c plus plus"
    assert normalize("C#") == "c sharp"


def test_exact_and_alias():
    assert V.check("blowfish").canonical == "Pufferfish"
    assert V.check("BLOWFISH").kind == "exact"
    assert V.check("ivory coast").canonical == "Cote d'Ivoire"


def test_symbols_do_not_collide():
    assert V.check("C").canonical == "C"
    assert V.check("c++").canonical == "C++"
    assert V.check("c#").canonical == "C#"


def test_fuzzy_one_typo():
    m = V.check("pufferfsh")
    assert m.canonical == "Pufferfish" and m.kind == "fuzzy"


def test_short_words_no_fuzzy():
    assert V.check("D").canonical is None


def test_exact_beats_fuzzy_alias():
    # the FAQ's example: "sea monkey" is one letter off the alias "sea donkey"
    assert V.check("sea monkey").canonical == "Sea monkey"
    assert V.check("sea donkey").canonical == "Threebanded Sheephead"


def test_unknown():
    assert V.check("zzzzzz").canonical is None
    assert V.check("").canonical is None


def test_edit_distance_swap():
    assert edit_distance("salmon", "slamon", 2) == 1
    assert edit_distance("abc", "xyz", 1) == 2


def test_typo_needs_same_first_letter():
    v = Validator({"Sledding": [], "Parrotfish": ["pollyfish"]})
    assert v.check("sleding").canonical == "Sledding"
    assert v.check("sleeping").canonical is None      # 2 edits on 8 letters: too far
    assert v.check("jellyfish").canonical is None     # first letter differs


def test_typo_limit_uses_shorter_word():
    v = Validator({"Spearfish": []})
    assert v.check("starfish").canonical is None


def test_v2_different_things_are_not_typos():
    v = Validator({"Tangelo": ["ugli"], "Cilantro": ["coriander"], "Lingonberry": ["cowberry"],
                   "Tuba": [], "Tambora": [], "Monochord": []})
    for wrong in ("Ugni", "Culantro", "Crowberry", "Tubax", "Tubo", "Tambura", "Manichord"):
        assert v.check(wrong).canonical is None, wrong


def test_v2_spacing_plural_possessive_and_letters():
    v = Validator({"Star fruit": [], "Cloves": [], "Pallas's cat": [], "Zloty": [], "Plains-wanderer": []})
    assert v.check("Starfruit").kind == "exact"
    assert v.check("Clove").canonical == "Cloves"
    assert v.check("Pallas cat").canonical == "Pallas's cat"
    assert v.check("Złoty").canonical == "Zloty"
    assert v.check("Plainswanderer").canonical == "Plains-wanderer"


def test_v2_real_typos_still_pass():
    v = Validator({"Kusimanse": [], "Psalmodicon": [], "Glass harmonica": [], "Lupophon": []})
    for typo, want in (("Kuzimanse", "Kusimanse"), ("Psalmodikon", "Psalmodicon"),
                       ("Glass armonica", "Glass harmonica"), ("Lupophone", "Lupophon")):
        assert v.check(typo).canonical == want, typo
