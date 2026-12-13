import pathlib
import pytest
from explainer import parse

F = pathlib.Path(__file__).parent / "real_messages.txt"
MSGS = [l.strip() for l in F.read_text().splitlines() if l.strip() and not l.startswith("#")] if F.exists() else []


@pytest.mark.skipif(not MSGS, reason="no captured real messages yet")
@pytest.mark.parametrize("msg", MSGS)
def test_real_message_parses(msg):
    out = parse(msg)
    assert out and all(len(t) == 3 for t in out)
