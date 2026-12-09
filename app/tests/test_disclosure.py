"""Online models: the request reaches the egress, unless it carries protected content.
The egress is replaced by a fake: nothing leaves this computer during the test."""
import json

import pytest

from pse_riman import config
config.ensure_vault()


class FakeEgress:
    def __init__(self):
        self.sent = []

    def stream_post(self, url, payload, **kw):
        self.sent.append((url, payload))
        ev = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "all right"}}
        yield f"data: {json.dumps(ev)}".encode()


@pytest.fixture
def fake(monkeypatch):
    from pse_riman.llm import backend as B
    f = FakeEgress()
    monkeypatch.setattr(B, "egress", lambda: f)
    return f


def test_clean_prompt_reaches_the_cloud(fake):
    from pse_riman.llm import backend as B
    r = B.make("claude").chat([B.Msg("user", "The archive has 175,187 files.")], max_tokens=50)
    assert len(fake.sent) == 1 and "api.anthropic.com" in fake.sent[0][0]
    assert "all right" in r.text


@pytest.mark.parametrize("leak", ["/home/someone/Desktop/x", "10.0.0.7", "aa:bb:cc:dd:ee:ff",
                                  "sk-ant-api03-" + "x" * 90])
def test_protected_content_never_leaves(fake, leak):
    from pse_riman.llm import backend as B
    from pse_riman.guardian.egress import EgressBlocked
    with pytest.raises(EgressBlocked, match="disclosure budget"):
        B.make("claude").chat([B.Msg("user", f"look at {leak}")], max_tokens=50)
    assert fake.sent == []


def test_writer_role_uses_the_cloud(fake):
    from pse_riman.llm import roles as R
    c = R.call("writer", "claude:claude-opus-5-5", "system", "Write a sentence.", max_tokens=50)
    assert c.error == "" and c.text == "all right"
