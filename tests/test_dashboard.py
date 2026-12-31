import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

from app.ado import AdoAuthError, AdoClient
from app.dashboard import BUILD_POLICY, STATUS_POLICY, Builder, check_results, current_sprints
from app.demo import demo_transport
from app.text import plain, sections


def build(days=14, override=None):
    demo = demo_transport()

    def handle(request):
        return (override and override(request)) or demo.handler(request)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            return await Builder(AdoClient(http, "demo"), days, datetime.now(timezone.utc)).build()

    return asyncio.run(run())


def test_only_my_active_tasks():
    data = build()
    assert {t["id"] for t in data["tasks"]} == {380, 385, 400, 405, 412, 415, 418, 421, 425, 427, 430}
    assert {t["id"] for t in data["tasks"] if t["group"] == "todo"} == {405, 425, 427, 430}
    assert {t["type"] for t in data["tasks"]} == {"Epic", "Feature", "User Story", "Task", "Bug"}


def test_tasks_prs_and_links_are_joined():
    data = build()
    task = next(t for t in data["tasks"] if t["id"] == 412)
    assert sorted(task["prs"]) == [871, 874]
    assert task["path"] == [380, 385, 400]
    assert {w["id"]: w["closed"] for w in task["links"]["child"]} == {440: True, 441: False}
    # PR completata: mostra la task anche se è chiusa e quindi non è in elenco
    assert [w["id"] for w in data["prs"][860]["items"]] == [391]


def test_period_and_reviews():
    assert set(build(14)["done"]) == {860, 855, 851, 846}
    assert len(build(90)["done"]) == 8
    assert set(build()["review"]) == {873, 877}


def test_attention():
    reasons = {a["id"]: (a["level"], a["reason"]) for a in build()["attention"]}
    assert reasons[876] == (0, "Conflitti da risolvere")
    assert reasons[868] == (0, "Modifiche richieste da Luca Ferri, 2 controlli falliti")
    assert reasons[881] == (0, "Controllo fallito: Test web-app")
    assert reasons[874][0] == 2
    assert reasons[415][1].startswith("Scaduta")
    assert reasons[421][1].startswith("In corso ma ferma")
    assert 879 not in reasons  # bozza
    assert 380 not in reasons  # un Epic con figli non è "fermo"


def test_missing_code_scope_keeps_tasks():
    data = build(override=lambda r: httpx.Response(403) if "/git/" in r.url.path else None)
    assert len(data["tasks"]) == 11
    assert data["open"] == []
    assert any("Pull request non caricate" in w for w in data["warnings"])


def test_missing_work_item_scope_keeps_prs():
    data = build(override=lambda r: httpx.Response(401) if "/wit/" in r.url.path else None)
    assert data["tasks"] == []
    assert len(data["open"]) == 6


@pytest.mark.parametrize("status", [203, 302, 401])
def test_bad_token(status):
    with pytest.raises(AdoAuthError):
        build(override=lambda r: httpx.Response(status))


def test_falls_back_to_projects():
    def override(r):
        if r.url.path == "/demo/_apis/git/pullrequests":
            return httpx.Response(404, json={"message": "no"})
        if r.url.path == "/demo/_apis/projects":
            return httpx.Response(200, json={"value": [{"id": "p1"}]})
        if r.url.path == "/demo/p1/_apis/git/pullrequests":
            return demo_transport().handler(httpx.Request("GET", str(r.url).replace("/demo/p1/", "/demo/")))

    assert len(build(override=override)["open"]) == 6


def test_large_batches_and_only_reads():
    sizes = []

    def override(r):
        assert r.method == "GET" or r.url.path.endswith(("/wiql", "/workitemsbatch"))
        if r.url.path.endswith("/wiql"):
            return httpx.Response(200, json={"workItems": [{"id": i} for i in range(1, 451)]})
        if r.url.path.endswith("/workitemsbatch"):
            sizes.append(len(json.loads(r.content)["ids"]))

    build(override=override)
    assert sorted(sizes, reverse=True)[:3] == [200, 200, 50]


def test_path_climbs_through_items_of_other_people():
    data = build()
    paths = {t["id"]: t["path"] for t in data["tasks"]}
    assert paths[421] == [381, 386, 401]  # Task sotto una User Story
    assert paths[430] == [381, 386]       # Bug direttamente sotto una Feature
    assert paths[380] == paths[425] == []
    assert data["nodes"][381]["assignee"] == "Anna Conti"
    assert 400 not in data["nodes"]       # è mia e attiva: sta già tra le attività


def relink(parents):
    """Sostituisce i padri nella risposta demo; un padre None non viene restituito."""
    demo = demo_transport()

    def override(r):
        if not r.url.path.endswith("/workitemsbatch") or b"$expand" not in r.content:
            return None
        items = demo.handler(r).json()["value"]
        for w in items:
            if w["id"] in parents:
                w["relations"] = [{"rel": "System.LinkTypes.Hierarchy-Reverse",
                                   "url": f"https://x/workItems/{parents[w['id']]}"}]
        return httpx.Response(200, json={"value": items})

    return override


def test_path_survives_loops_and_missing_parents():
    data = build(override=relink({381: 401, 415: 999}))
    paths = {t["id"]: t["path"] for t in data["tasks"]}
    assert paths[421] == [381, 386, 401] or len(paths[421]) == len(set(paths[421]))
    assert paths[415] == []  # il padre 999 non esiste o non è accessibile


def test_whose_turn():
    turns = {}
    for a in build()["attention"]:
        turns.setdefault(a["turn"], set()).add(a["id"])
    assert turns["others"] == {871}                 # la mia PR in review
    assert {868, 876, 874, 873, 877, 415} <= turns["me"]  # da correggere, completare, revisionare
    assert 879 not in turns["me"] | turns["others"]  # la bozza non aspetta nessuno


def test_current_sprint_marks_only_its_items():
    tasks = {t["id"]: t for t in build()["tasks"]}
    assert {i for i, t in tasks.items() if t["sprintEnd"]} == {400, 412, 415, 418, 421, 427}
    assert tasks[380]["sprint"] == ""
    assert tasks[425]["sprint"] == "Sprint 15"


def test_current_sprints_boundaries_and_nesting():
    node = lambda name, a, b, *kids: {"name": name, "children": list(kids), "attributes": {
        "startDate": f"2026-{a}T00:00:00Z", "finishDate": f"2026-{b}T00:00:00Z"}}
    root = {"name": "P", "children": [
        node("R1", "12-01", "12-31", node("S1", "12-01", "12-14"), node("S2", "12-15", "12-28")),
        {"name": "Senza date"}]}
    assert current_sprints(root, "2026-12-14") == {"P\\R1\\S1": "2026-12-14"}  # ultimo giorno incluso
    assert current_sprints(root, "2026-12-15") == {"P\\R1\\S2": "2026-12-28"}
    assert current_sprints(root, "2026-12-30") == {"P\\R1": "2026-12-31"}
    assert current_sprints(root, "2027-01-05") == {}


def test_sprint_failure_keeps_tasks():
    data = build(override=lambda r: httpx.Response(404) if "classificationnodes" in r.url.path else None)
    assert len(data["tasks"]) == 11
    assert any("Sprint non caricati" in w for w in data["warnings"])


def test_check_results():
    rule = lambda status, type_=BUILD_POLICY, settings=None, **c: {"status": status, "configuration": {
        "type": {"id": type_}, "settings": {"displayName": "CI", **(settings or {})}, **c}}
    status = lambda id_, state, it=1, name="lint": {"id": id_, "state": state, "iterationId": it,
                                                    "context": {"name": name, "genre": "x"}}
    reviewers = "fa4e907d-c16b-4a4c-9dfa-4906e5d171dd"
    for policies, statuses, expected in [
        ([], [], ("none", [])),
        ([rule("rejected", reviewers)], [], ("none", [])),
        ([rule("rejected")], [], ("failed", ["CI"])),
        ([rule("rejected", isEnabled=False)], [], ("none", [])),
        ([rule("approved"), rule("running")], [], ("pending", [])),
        ([rule("approved"), rule("queued")], [], ("pending", [])),
        ([rule("approved"), rule("queued", settings={"manualQueueOnly": True})], [], ("passed", [])),
        ([rule("approved"), rule("queued", STATUS_POLICY)], [], ("pending", [])),
        ([rule("approved")], [status(1, "pending")], ("pending", [])),
        ([rule("approved")], [status(1, "notApplicable")], ("passed", [])),
        ([rule("running")], [status(1, "failed")], ("failed", ["lint"])),
        ([], [status(2, "succeeded"), status(1, "failed")], ("passed", [])),  # vale l'ultimo
        ([], [status(1, "succeeded"), status(2, "error", 2)], ("failed", ["lint"])),
    ]:
        assert check_results(policies, statuses) == expected


def test_checks_failure_keeps_prs():
    data = build(override=lambda r: httpx.Response(403) if "/policy/" in r.url.path else None)
    assert len(data["open"]) == 6
    assert sum("Controlli delle PR" in w for w in data["warnings"]) == 1
    assert {data["prs"][i]["checks"] for i in data["open"]} == {"unknown"}


def test_plain_text():
    for html, expected in [
        ("", ""),
        ("<div>Uno</div><div><br></div><div>Due &amp; <b>tre</b></div>", "Uno\n\nDue & tre"),
        ("<p>Uno</p><p>Due</p>", "Uno\n\nDue"),
        ("Fai:<ul><li><div>a</div></li><li>b<ul><li>c</li></ul></li></ul>Fine", "Fai:\n• a\n• b\n  • c\nFine"),
        ("<ol><li><p>a</p></li><li>b</li></ol>", "1. a\n2. b"),
        ("<style>x{}</style><script>alert(1)</script>ok&nbsp;<img src=x>", "ok [immagine]"),
        ("a &lt;b&gt; 1 < 2", "a <b> 1 < 2"),
        ("<div>senza chiusura<li>x", "senza chiusura\n• x"),
    ]:
        assert plain(html) == expected


def test_sections():
    assert sections({"fields": {"System.Description": "<div><br></div>"}}) == []
    item = {"fields": {"System.Description": "- `List<int>`"}, "multilineFieldsFormat": {"System.Description": "markdown"}}
    assert sections(item) == [{"title": "Descrizione", "text": "- `List<int>`"}]


def test_item_text_endpoint():
    from starlette.testclient import TestClient
    from app import main
    http = TestClient(main.app, base_url="http://localhost")
    get = lambda id_: http.get(f"/api/items/{id_}/text")
    assert [s["title"] for s in get(412).json()["sections"]] == ["Descrizione", "Criteri di accettazione"]
    assert get(415).json()["sections"][0]["text"].startswith("1. Apri")
    assert get(425).json() == {"sections": []}
    assert get(99999).status_code == 502
    assert get("0").status_code == get("abc").status_code == 422
