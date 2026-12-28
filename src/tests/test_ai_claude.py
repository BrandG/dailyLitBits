"""ai._claude_complete against a fake client: no network, no key needed."""
from types import SimpleNamespace as NS

import pytest

import ai


class FakeMessages:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def _response(blocks, stop_reason="end_turn", category=None):
    return NS(content=blocks, stop_reason=stop_reason,
              stop_details=NS(category=category) if category else None,
              usage=NS(input_tokens=465, output_tokens=60), model="m")


@pytest.fixture
def fake(monkeypatch):
    def install(response):
        plain, beta = FakeMessages(response), FakeMessages(response)
        monkeypatch.setattr(ai, "claude", NS(messages=plain, beta=NS(messages=beta)))
        return plain, beta
    return install


def test_text_blocks_are_joined_and_thinking_ignored(fake):
    fake(_response([NS(type="thinking", thinking=""),
                    NS(type="text", text=" Alice falls "), NS(type="text", text="down. ")]))
    assert ai._claude_complete("p", model="claude-haiku-5-5") == "Alice falls down."
    assert ai.last_usage["output_tokens"] == 60


def test_refusal_returns_none_so_the_chain_skips_the_chunk(fake):
    fake(_response([], stop_reason="refusal", category="general_harms"))
    assert ai._claude_complete("p", model="claude-sonnet-5-6") is None


def test_haiku_gets_no_fallbacks_sonnet_does(fake):
    plain, beta = fake(_response([NS(type="text", text="ok")]))
    ai._claude_complete("p", model="claude-haiku-5-5")
    ai._claude_complete("p", model="claude-sonnet-5-6")
    assert len(plain.calls) == 1 and "fallbacks" not in plain.calls[0]
    assert beta.calls[0]["fallbacks"] == "default"
    assert beta.calls[0]["betas"] == [ai.FALLBACK_BETA]
    assert plain.calls[0]["output_config"] == {"effort": "low"}


def test_model_override_routes_a_recap_to_claude_even_on_gemini(fake, monkeypatch):
    monkeypatch.setattr(ai, "PROVIDER", "gemini")
    plain, _ = fake(_response([NS(type="text", text="Previously: a rabbit.")]))
    assert ai.generate_recap("text", model="claude-haiku-5-5") == "Previously: a rabbit."
    assert "text" in plain.calls[0]["messages"][0]["content"]


def test_no_key_means_no_call(monkeypatch):
    monkeypatch.setattr(ai, "claude", None)
    assert ai._claude_complete("p") is None
