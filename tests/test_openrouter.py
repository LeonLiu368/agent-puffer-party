import pytest

from puffer_bench.agents.base import Observation, PlayerView
from puffer_bench.agents.openrouter import (AdapterError, OpenRouterAgent, PROMPT_VERSION, URL, parse_answer, reasoning_text,
                                            parse_spec)


def obs(**kw):
    base = dict(category="Name a fish", category_id="fish", used_answers=["Salmon"], my_seat=0,
                my_hearts=2, my_meter=40, meter_target=600, held_for_ms=1200.0,
                last_reject="tunna", last_reject_reason="invalid", attempts_this_turn=1,
                players=[PlayerView(0, "me", 2, True), PlayerView(1, "bot", 1, True)])
    base.update(kw)
    return Observation(**base)


def ok_response(text="Pufferfish", completion=12, reasoning=0, cost=0.0001):
    return 200, {
        "model": "test/model", "provider": "TestProvider",
        "choices": [{"message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 150, "completion_tokens": completion, "cost": cost,
                  "completion_tokens_details": {"reasoning_tokens": reasoning}},
    }


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, body))
        return self.responses.pop(0)


def agent(transport, **kw):
    return OpenRouterAgent(model="test/model", api_key="sk-test", transport=transport,
                           sleep=lambda s: None, **kw)


def test_request_shape_and_provider_pin():
    t = FakeTransport([ok_response()])
    a = agent(t, provider_order=["anthropic"], reasoning={"effort": "low"})
    act = a.act(obs())
    url, headers, body = t.calls[0]
    assert url == URL
    assert headers["Authorization"] == "Bearer sk-test"
    assert body["model"] == "test/model"
    assert body["provider"] == {"order": ["anthropic"], "allow_fallbacks": False}
    assert body["reasoning"] == {"effort": "low"}
    assert body["usage"] == {"include": True}
    user = body["messages"][1]["content"]
    assert "Name a fish" in user and "Salmon" in user and "tunna" in user
    assert "fuse" not in user.lower()      # no hidden information leaks
    assert act.answer == "Pufferfish"


def test_virtual_time_and_usage():
    t = FakeTransport([ok_response(completion=50, reasoning=30, cost=0.002)])
    act = agent(t, base_ms=400, ms_per_token=20).act(obs())
    assert act.elapsed_ms == 400 + 20 * 50
    assert act.usage["reasoning_tokens"] == 30
    assert act.usage["cost_usd"] == 0.002
    assert act.usage["provider"] == "TestProvider"


def test_retries_then_success_not_charged():
    t = FakeTransport([(429, {"error": {"message": "rate"}}), (503, None), ok_response()])
    act = agent(t).act(obs())
    assert act.usage["retries"] == 2
    assert act.elapsed_ms == 3000 + 20 * 12


def test_gives_up_after_retries():
    t = FakeTransport([(503, None)] * 10)
    with pytest.raises(AdapterError):
        agent(t, max_retries=2).act(obs())


def test_bad_request_is_not_retried():
    t = FakeTransport([(400, {"error": {"message": "bad model"}})])
    with pytest.raises(AdapterError):
        agent(t).act(obs())
    assert len(t.calls) == 1


def test_missing_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    a = OpenRouterAgent(model="x/y", transport=FakeTransport([ok_response()]))
    with pytest.raises(AdapterError):
        a.act(obs())


def test_parse_answer():
    assert parse_answer("Answer: Pufferfish.") == "Pufferfish"
    assert parse_answer('"Koi"\nbecause it is a fish') == "Koi"
    assert parse_answer("") == ""


def test_parse_spec():
    a = parse_spec("openrouter:anthropic/some-model@anthropic,amazon-bedrock")
    assert a.model == "anthropic/some-model"
    assert a.provider_order == ["anthropic", "amazon-bedrock"]
    assert parse_spec("openrouter:meta/x:free").model == "meta/x:free"


def test_reasoning_text_is_logged_when_the_provider_sends_it():
    code, data = ok_response()
    data["choices"][0]["message"]["reasoning"] = "Salmon is used; pick something rarer."
    act = agent(FakeTransport([(code, data)])).act(obs())
    assert act.usage["reasoning_text"] == "Salmon is used; pick something rarer."
    assert agent(FakeTransport([ok_response()])).act(obs()).usage["reasoning_text"] == ""


def test_reasoning_text_reads_details_and_skips_encrypted_parts():
    msg = {"reasoning_details": [{"type": "reasoning.summary", "summary": "think about rare fish"},
                                 {"type": "reasoning.encrypted", "data": "xxxx"},
                                 {"type": "reasoning.text", "text": "Oarfish is rare."}]}
    assert reasoning_text(msg) == "think about rare fish\nOarfish is rare."
    assert reasoning_text({"reasoning": "x" * 20_000}) == "x" * 8_000


def test_explain_reason_is_logged_and_not_charged():
    t = FakeTransport([ok_response(text="Oarfish\nReason: rare deep-sea fish, few would name it", completion=16)])
    act = agent(t, base_ms=400, ms_per_token=20, explain=True).act(obs())
    assert act.answer == "Oarfish"
    assert act.usage["explain"] == "rare deep-sea fish, few would name it"
    charged = 16 - act.usage["explain_tokens_est"]
    assert 1 <= charged < 16 and act.elapsed_ms == 400 + 20 * charged
    assert "two lines" in t.calls[0][2]["messages"][0]["content"]


def test_explain_off_by_default_and_parsed_from_spec():
    t = FakeTransport([ok_response(text="Oarfish")])
    act = agent(t).act(obs())
    assert "explain" not in act.usage
    assert "No explanation" in t.calls[0][2]["messages"][0]["content"]
    assert parse_spec("openrouter:x/y?explain=on").explain is True
    with pytest.raises(ValueError):
        parse_spec("openrouter:x/y?explain=yes")


def test_prompt_rules_and_version():
    t = FakeTransport([ok_response(), ok_response()])
    act = agent(t).act(obs(meter_target=600))
    sys600 = t.calls[0][2]["messages"][0]["content"]
    agent(t).act(obs(meter_target=5000))
    sys5000 = t.calls[1][2]["messages"][0]["content"]
    for rule in ("last player with hearts", "passes the puffer", "at least 8 seconds", "per token you write"):
        assert rule in sys600 and rule in sys5000
    assert "extra heart" in sys600 and "extra heart" not in sys5000   # unreachable at 5000
    assert act.usage["prompt_version"] == PROMPT_VERSION == "v9"


def test_user_message_lists_own_answers_once_with_labels():
    from puffer_bench.agents.base import Observation
    from puffer_bench.agents.openrouter import build_user_message
    mine = [("Thrips", "invalid", None, None, True), ("Ant", "repeat", None, None, True),
            ("Thrips", "invalid", None, None, True), ("", "invalid", None, None, True)]
    obs = Observation("Name an insect", "insects", ["Ant"], 0, 1, 0, 5000, 3000, "", "invalid", 4, my_answers=mine)
    msg = build_user_message(obs)
    assert ("Your answers in this category: Ant (rejected, already used, this turn), "
            "Thrips (rejected, not accepted, this turn), (empty answer) (rejected, not accepted, this turn).") in msg
    old = Observation("x", "c", [], 0, 1, 0, 5000, 0, "Zzz", "invalid", 1)          # no log: last reject still shown
    assert "Zzz (rejected, not accepted, this turn)" in build_user_message(old)


def test_simulator_passes_the_turns_rejects():
    import random
    from puffer_bench.agents.base import Action, Agent
    from puffer_bench.categories import Category
    from puffer_bench.rules import Settings
    from puffer_bench.simulator import Game
    from puffer_bench.swap import make_policy

    class Seq(Agent):
        simulated_time = True
        def __init__(self, name, moves):
            self.name, self.moves, self.seen = name, moves, []
        def act(self, obs):
            self.seen.append(list(obs.rejected_this_turn))
            return Action(self.moves.pop(0) if self.moves else "Apple", 500)

    cat = Category("c", "Name a fruit", "closed", {"Apple": [], "Pear": [], "Plum": []},
                   {"Apple": "plankton", "Pear": "plankton", "Plum": "plankton"})
    a, b = Seq("a", ["Zzz", "Yyy", "Pear"]), Seq("b", ["Zzz", "Pear", "Plum"])
    Game([a, b], [cat], 1, make_policy("never"), Settings(max_turns=2)).play()
    first = a if a.seen and a.seen[0] == [] and len(a.seen) >= 3 else b
    assert first.seen[1] == [("Zzz", "invalid")]
    assert first.seen[2][-1][1] in ("invalid", "repeat") and len(first.seen[2]) == 2


def test_prompt_states_the_clock_in_seconds():
    from puffer_bench.agents.openrouter import system_prompt
    p = system_prompt(5000, explain=True)
    assert "each answer costs 3 seconds, plus 0.02 seconds per token" in p
    assert "3 + 5 = 8 seconds" in p and "Line 2 (the reason) is free." in p
    fast = system_prompt(5000, base_ms=3000, ms_per_token=10)
    assert "3 + 2.5 = 5.5 seconds" in fast and "free" not in fast


def test_earlier_rejects_carry_across_turns_in_a_category():
    from puffer_bench.agents.base import Action, Agent, Observation
    from puffer_bench.agents.openrouter import build_user_message
    from puffer_bench.categories import Category
    from puffer_bench.rules import Settings
    from puffer_bench.simulator import Game
    from puffer_bench.swap import make_policy

    class Seq(Agent):
        simulated_time = True
        def __init__(self, name, moves):
            self.name, self.moves, self.seen = name, moves, []
        def act(self, obs):
            self.seen.append(obs)
            return Action(self.moves.pop(0) if self.moves else "", 500)

    ans = {f"A{i}": [] for i in range(20)}
    cat = Category("c", "Name a thing", "closed", ans, {a: "plankton" for a in ans})
    a = Seq("a", ["Mercury", "A1", "A3", "A5"])
    b = Seq("b", ["A2", "A4", "A6"])
    Game([a, b], [cat], 3, make_policy("never"), Settings(max_turns=4)).play()
    later = [o for o in a.seen if o.attempts_this_turn == 0][1:]
    assert later and later[0].my_answers[:2] == [("Mercury", "invalid", None, None, False), ("A1", "valid", "plankton", 10, False)]
    msg = build_user_message(later[0])
    assert "Your answers in this category: Mercury (rejected, not accepted), A1 (accepted, plankton, 10 pts)" in msg
    seen_m = [o for o in b.seen if any(t == "Mercury" for t, *_ in o.others_answers)]   # b sees a's miss
    assert seen_m and ("Mercury", "invalid", None, None) in seen_m[0].others_answers
    assert "Other players' answers in this category: Mercury (rejected, not accepted)" in build_user_message(seen_m[0])
    assert all(t != "Mercury" for o in a.seen for t, *_ in o.others_answers)    # own answers are not listed as others'
    obs = Observation("x", "c", [], 0, 1, 0, 5000, 0, None, None, 0)
    assert "Your answers" not in build_user_message(obs) and "Other players" not in build_user_message(obs)


def test_wordnet_synonyms_map_to_official_answers_only():
    from puffer_bench.categories import DEFAULT_BANK, load_bank
    c = {x.id: x for x in load_bank(DEFAULT_BANK)}
    assert c["fruits"].validator.check("Carambola").canonical == "Star fruit"
    assert c["fruits"].validator.check("Pitanga").canonical == "Surinam cherry"
    assert c["insects"].validator.check("Ladybird").canonical == "Ladybug"
    assert c["prog_langs"].validator.check("Mercury").canonical is None
    assert c["stick_sports"].validator.check("Ball").canonical is None


def test_user_message_caps_own_answers_and_keeps_accepted():
    from puffer_bench.agents.base import Observation
    from puffer_bench.agents.openrouter import build_user_message
    mine = [(f"G{i}", "valid", "rare", 60, False) for i in range(21)] + [("Kunzite", "valid", "deepcut", 85, False)]
    obs = Observation("Name a gemstone", "gemstones", [], 0, 1, 0, 5000, 0, None, None, 0, my_answers=mine,
                      others_answers=[("Ruby", "valid", "plankton", 10), ("Ruby", "repeat", None, None)])
    msg = build_user_message(obs)
    assert "Kunzite (accepted, deep cut, 85 pts) (+2 earlier)." in msg and "G0 " not in msg
    assert "Ruby (accepted, plankton, 10 pts)." in msg and "already used" not in msg


def test_simulator_tracks_own_valid_answers_per_category():
    from puffer_bench.agents.base import Action, Agent
    from puffer_bench.categories import Category
    from puffer_bench.rules import Settings
    from puffer_bench.simulator import Game
    from puffer_bench.swap import make_policy

    class Seq(Agent):
        simulated_time = True
        def __init__(self, name, moves):
            self.name, self.moves, self.seen = name, moves, []
        def act(self, obs):
            self.seen.append(obs)
            return Action(self.moves.pop(0) if self.moves else "", 500)

    cat = Category("c", "Name a thing", "closed", {"A": [], "B": [], "C": [], "D": []},
                   {"A": "plankton", "B": "rare", "C": "plankton", "D": "plankton"})
    a, b = Seq("a", ["A", "B"]), Seq("b", ["C", "D"])
    Game([a, b], [cat], 5, make_policy("never"), Settings(max_turns=3)).play()
    first = a if a.seen[0].my_answers == [] and len(a.seen) > 1 else b
    assert len(first.seen[1].my_answers) == 1 and first.seen[1].my_answers[0][3] in (10, 60)


def test_others_answers_cap_and_dedupe():
    from puffer_bench.agents.openrouter import build_user_message
    rej = [(f"X{i}", "invalid", None, None) for i in range(50)] + [("x3", "invalid", None, None), ("Lowly", "shallow", None, None)]
    obs = Observation("x", "c", [], 0, 1, 0, 5000, 0, None, None, 0, others_answers=rej)
    line = [l for l in build_user_message(obs).splitlines() if l.startswith("Other players")][0]
    assert "Lowly (rejected, too common)" in line and "(+11 earlier)" in line
    import re
    assert len(re.findall(r"\b[Xx]3\b", line)) == 1
