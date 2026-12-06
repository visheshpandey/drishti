"""Ask Drishti: the LLM is mocked; tools run on demo data."""
from fastapi.testclient import TestClient

from app.assistant import agent, tools
from app.assistant.llm import Step
from app.main import app


class FakeLLM:
    """Replays scripted Steps and records what it was sent."""

    def __init__(self, steps):
        self.steps, self.calls = list(steps), []

    def step(self, system, messages, tool_decls):
        self.calls.append((list(messages), tool_decls))
        return self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]


def call(name, **args):
    return Step(tool_calls=[{"id": "c0", "name": name, "args": args}])


def test_tool_loop_returns_answer_cards_and_demo_provenance():
    llm = FakeLLM([call("list_cities"), call("pm_map", state="Punjab"), Step(text="Done.")])
    out = agent.run("q", [], llm)
    assert out["answer"] == "Done."
    assert [t["name"] for t in out["tool_calls"]] == ["list_cities", "pm_map"]
    assert out["cards"] and out["cards"][0]["type"] == "pm_districts"
    assert out["provenance"] in ("demo", "mixed")  # demo mode passes through; never "live"
    tool_msg = llm.calls[-1][0][-1]
    assert tool_msg["role"] == "tool" and tool_msg["results"][0]["response"]["provenance"]["mode"] == "demo"


def test_invalid_arguments_become_tool_errors_not_crashes():
    llm = FakeLLM([call("air_trace", city="atlantis"), call("air_trace", city="delhi", bogus=1),
                   call("simulate_trees", city="delhi", canopy_add_pct=99), call("nope"), Step(text="ok")])
    out = agent.run("q", [], llm)
    assert len(out["tool_calls"]) == 4 and all("error" in t for t in out["tool_calls"])
    assert out["answer"] == "ok"


def test_tool_call_cap():
    llm = FakeLLM([call("list_cities")])  # model never stops asking
    out = agent.run("q", [], llm)
    assert len(out["tool_calls"]) == agent.MAX_TOOL_CALLS
    assert llm.calls[-1][1] is None  # final turn is forced without tools


def test_validate_rules():
    assert tools.validate("simulate_trees", {"city": "delhi", "canopy_add_pct": 10, "top_n": 5.0})["top_n"] == 5
    for bad in [("air_trace", {}), ("air_trace", {"city": "x"}), ("pm_map", {"zzz": 1}), ("what_if", {"city": "delhi", "reductions": [{"source": "a"}]})]:
        try:
            tools.validate(*bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_http_503_without_key(monkeypatch):
    for k in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(k, "")
    monkeypatch.setattr("app.assistant.settings._dotenv", lambda: {})
    c = TestClient(app)
    assert c.get("/api/ask/status").json()["enabled"] is False
    r = c.post("/api/ask", json={"question": "hi"})
    assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["detail"]


def test_http_ask_with_mocked_llm(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr("app.routers.ask.make_client", lambda: FakeLLM([call("list_aois"), Step(text="hello")]))
    r = TestClient(app).post("/api/ask", json={"question": "hi", "history": [{"role": "user", "content": "x"}]})
    assert r.status_code == 200 and r.json()["answer"] == "hello" and r.json()["tool_calls"][0]["name"] == "list_aois"
