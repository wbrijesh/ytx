from ytx.captions import Track, choose, same_language, spoken_language


def T(lang, kind="manual"):
    return Track(lang=lang, name=lang, kind=kind)


# Manual tracks come first, as YouTube lists them.
RICK = [T("en"), T("de-DE"), T("ja"), T("en", "generated")]


def test_same_language_ignores_region():
    assert same_language("de", "de-DE")
    assert same_language("pt-BR", "pt")
    assert not same_language("en", "es")


def test_spoken_language_comes_from_generated_track():
    assert spoken_language(RICK) == "en"
    assert spoken_language([T("fr"), T("ja")]) == "fr"
    assert spoken_language([]) is None


def test_default_is_manual_in_spoken_language():
    c = choose(RICK, [])
    assert (c.lang, c.kind) == ("en", "manual")


def test_default_falls_back_to_generated():
    c = choose([T("de"), T("hi", "generated")], [])
    assert (c.lang, c.kind) == ("hi", "generated")


def test_no_generated_refuses_generated_only():
    assert choose([T("de"), T("hi", "generated")], [], allow_generated=False) is None


def test_language_priority_order():
    assert choose(RICK, ["fr", "ja", "en"]).lang == "ja"


def test_region_match_when_no_exact_match():
    assert choose(RICK, ["de"]).lang == "de-DE"


def test_exact_match_beats_region_match():
    assert choose([T("en-GB"), T("en")], ["en"]).lang == "en"


def test_missing_language():
    assert choose(RICK, ["hi"]) is None


def test_nothing_to_choose():
    assert choose([], []) is None
    assert choose([], ["en"]) is None
