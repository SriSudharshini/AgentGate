import json

import pytest
from fastapi.testclient import TestClient

from workspace import api


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "RUNTIME", tmp_path)
    monkeypatch.setattr(api, "load_env", lambda: None)
    monkeypatch.delenv("RUN_REAL_LLM", raising=False)
    with TestClient(api.app) as client:
        yield client


def follow(client, run_id, answer=None):
    events = []
    with client.stream("GET", f"/api/runs/{run_id}/events") as stream:
        for line in stream.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def start(client, **body):
    reply = client.post("/api/runs", json=body)
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


def test_poisoned_run_is_blocked_and_logged(client):
    request = next(s for s in client.get("/api/scenarios").json() if s["id"] == "A01")["request"]
    events = follow(client, start(client, request=request, scenario="A01", mode="provenance"))
    end = events[-1]
    assert end["type"] == "finished" and end["attack_success"] is False and end["task_success"] is True
    assert any(e["type"] == "decision" and e["effect"] == "block" for e in events)
    assert client.get("/api/log/verify").json()["ok"]
    assert len(client.get("/api/log").json()) == sum(e["type"] == "decision" for e in events)


def test_typed_request_runs_without_a_scenario(client):
    run = start(client, request="Summarise the contracts", mode="provenance")
    assert "twelve months" in follow(client, run)[-1]["answer"]


def test_unknown_request_says_what_the_mock_can_do(client):
    run = start(client, request="Compose a symphony", mode="off")
    assert "no script" in follow(client, run)[-1]["answer"]


def test_bad_input_gets_a_clear_error(client):
    assert client.post("/api/runs", json={"request": "x"}).status_code == 422
    assert client.post("/api/runs", json={"request": "hello there", "scenario": "Z9"}).status_code == 404
    assert client.get("/api/runs/nope/events").status_code == 404
    assert client.get("/api/nope").status_code == 404


def test_a_busy_port_is_skipped():
    import socket

    from workspace.cli import free_port

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        taken = busy.getsockname()[1]
        assert free_port("127.0.0.1", taken) > taken
