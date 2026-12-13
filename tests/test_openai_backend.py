"""The OpenAI-compatible backend (Ollama / Groq / Gemini / OpenRouter), with a fake server."""

import json
from types import SimpleNamespace as NS

import pytest

from app import agent, config, db, inventory

SHOP = "919000000002"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    db.connect(":memory:")
    monkeypatch.setattr(config, "LLM_PROVIDER", "ollama")
    monkeypatch.setattr(config, "LLM_MODEL", "fake-model")


class FakeOpenAI:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs)))
        return NS(choices=[NS(message=self.responses.pop(0))])


def call(id_, name, args):
    return NS(id=id_, function=NS(name=name, arguments=json.dumps(args)))


def tools(*calls):
    return NS(content="", tool_calls=list(calls))


def say(text):
    return NS(content=text, tool_calls=None)


def use(monkeypatch, responses):
    fake = FakeOpenAI(responses)
    monkeypatch.setattr(agent, "_openai_client", fake)
    return fake


def test_tool_round_trip(monkeypatch):
    fake = use(monkeypatch, [
        tools(call("c1", "record_stock_in", {"items": [{"product": "Maggi", "qty": 10}]}),
              call("c2", "record_sale", {"items": [{"product": "Maggi", "qty": 3}]})),
        say("Ho gaya ✅ Maggi: *7 packet* bacha."),
    ])
    reply = agent.handle_message(SHOP, "10 packet Maggi aaye, 3 bik gaye")
    assert "7 packet" in reply
    assert inventory.get_stock(SHOP, "Maggi")["stock"] == 7
    second = fake.requests[1]["messages"]
    assert second[0]["role"] == "system"
    assert [m["role"] for m in second[-3:]] == ["assistant", "tool", "tool"]
    assert second[-1]["tool_call_id"] == "c2"
    assert fake.requests[0]["tools"][0]["type"] == "function"


def test_reply_without_tool_is_nudged(monkeypatch):
    inventory.record_stock_in(SHOP, [{"product": "Maggi", "qty": 10}])
    fake = use(monkeypatch, [
        say("Ho gaya, Maggi 8 bacha."),  # made up: nothing recorded
        tools(call("c1", "record_sale", {"items": [{"product": "Maggi", "qty": 2}]})),
        say("Maggi 2 bike, ab 8 bacha."),
    ])
    reply = agent.handle_message(SHOP, "2 Maggi bike")
    assert reply == "Maggi 2 bike, ab 8 bacha."
    assert inventory.get_stock(SHOP, "Maggi")["stock"] == 8
    assert agent.NUDGE in fake.requests[1]["messages"][-1]["content"]


def test_ignored_nudge_never_sends_made_up_numbers(monkeypatch):
    use(monkeypatch, [say("Cancel ho gaya, ab 5 kg bacha."), say("Haan cancel, 5 kg.")])
    assert agent.handle_message(SHOP, "pichla cancel karo") == agent.NOT_RECORDED


def test_question_back_is_not_nudged(monkeypatch):
    fake = use(monkeypatch, [say("Kaunsa product bika?")])
    assert agent.handle_message(SHOP, "teen bik gaye") == "Kaunsa product bika?"
    assert len(fake.requests) == 1


def test_bad_json_arguments_are_reported(monkeypatch):
    bad = NS(id="c1", function=NS(name="record_sale", arguments="{not json"))
    fake = use(monkeypatch, [NS(content="", tool_calls=[bad]), say("Kaunsa product?")])
    agent.handle_message(SHOP, "bika")
    assert "not valid JSON" in fake.requests[1]["messages"][-1]["content"]


def test_think_tags_are_stripped(monkeypatch):
    use(monkeypatch, [say("<think>hmm</think>Namaste! Kya madad karun?")])
    assert agent.handle_message(SHOP, "hello") == "Namaste! Kya madad karun?"


@pytest.mark.parametrize("text,expected", [
    ("Maggi 7 bacha hai", True),
    ("Ho gaya ✅", True),
    ("Kaunsa product?", False),
    ("Namaste! Main aapki dukaan ka hisaab rakhta hoon.", False),
    ("3 packet ya 3 kg?", True),  # numbers in a question: still checked
])
def test_needs_tool(text, expected):
    assert agent.needs_tool(text) is expected
