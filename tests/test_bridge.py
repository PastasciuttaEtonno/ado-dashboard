"""Il ponte MCP provato via HTTP, come lo usa Claude."""
import json

import pytest
from starlette.testclient import TestClient

from app import main

HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture(scope="module")
def http():
    with TestClient(main.app, base_url="http://localhost:8080") as client:
        yield client


def rpc(http, method, params=None, **headers):
    return http.post("/mcp", headers={**HEADERS, **headers},
                     json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


def call(http, name, **args):
    r = rpc(http, "tools/call", {"name": name, "arguments": args})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def test_tools_are_read_only(http):
    tools = rpc(http, "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == {"tocca_a_me", "attivita", "pull_request"}
    assert all(t["annotations"]["readOnlyHint"] for t in tools)


def test_my_turn(http):
    data = call(http, "tocca_a_me")
    assert data["demo"] is True
    assert [a["id"] for a in data["aspetti_altri"]] == [871]
    assert {868, 881, 415} <= {a["id"] for a in data["tocca_a_te"]}


def test_items_filters(http):
    bugs = call(http, "attivita", tipo="bug")["attivita"]
    assert {b["id"] for b in bugs} == {415, 430}
    assert bugs[0]["percorso"][0].startswith("Epic ")
    assert call(http, "attivita", solo_sprint_corrente=True)["totale"] == 6
    assert {t["id"] for t in call(http, "attivita", cerca="account cliente")["attivita"]} == {421, 430}


def test_pull_requests(http):
    prs = call(http, "pull_request", repo="payments", solo_aperte=True)["pull_request"]
    assert [p["id"] for p in prs] == [876, 868, 871]  # dalla più recente
    assert prs[1]["controlli_falliti"] == ["Test payments-api", "copertura"]


def test_foreign_host_and_origin_are_refused(http):
    assert rpc(http, "tools/list", Host="evil.example").status_code >= 400
    assert rpc(http, "tools/list", Origin="https://evil.example").status_code >= 400


def test_configuration_error_reaches_claude(http, monkeypatch):
    monkeypatch.setattr(main, "DEMO", False)
    monkeypatch.setattr(main, "ORG", "acme")
    result = rpc(http, "tools/call", {"name": "tocca_a_me", "arguments": {}}).json()["result"]
    assert result["isError"] and "ADO_PAT" in result["content"][0]["text"]
