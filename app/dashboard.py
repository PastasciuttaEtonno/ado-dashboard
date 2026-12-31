"""Trasforma le risposte di Azure DevOps nei soli dati che la pagina mostra."""
import asyncio
import re
from datetime import datetime, timedelta
from urllib.parse import quote, unquote

from .ado import AdoError

MAX_ITEMS = 5000
PR_OLD_DAYS = 5       # una mia PR aperta da almeno N giorni
REVIEW_OLD_DAYS = 3   # una review che mi aspetta da almeno N giorni
TASK_STALE_DAYS = 10  # in corso senza modifiche da N giorni (esclusi Epic, Story ecc. con figli)
DUE_SOON_DAYS = 3

GROUPS = {"Proposed": "todo", "InProgress": "doing", "Resolved": "doing"}
PR_LINK = re.compile(r"^vstfs:///Git/PullRequestId/[^/]+/[^/]+/(\d+)$", re.I)
RELATIONS = {
    "System.LinkTypes.Hierarchy-Reverse": "parent",
    "System.LinkTypes.Hierarchy-Forward": "child",
    "System.LinkTypes.Related": "related",
}
BUILD_POLICY = "0609b952-1397-4640-95ec-e00a01b2c241"  # tipo di regola "Build", uguale ovunque
STATUS_POLICY = "cbdc66da-9728-4af8-aada-9a5a32e4a226"  # tipo di regola "Status": attende un esito esterno
BRIEF = ["System.Id", "System.Title", "System.TeamProject", "System.WorkItemType", "System.State"]


def parse(value):
    return datetime.fromisoformat(value) if value else None


def links_of(w):
    links = {"parent": [], "child": [], "related": []}
    for rel in w.get("relations") or []:
        if kind := RELATIONS.get(rel["rel"]):
            links[kind].append(int(rel["url"].rsplit("/", 1)[1]))
    return links


def current_sprints(node, today, parent=""):
    """Gli sprint che contengono `today`, come {percorso: ultimo giorno}.

    Se è in corso anche un livello superiore (per esempio una release), conta solo il più interno.
    """
    path = f"{parent}\\{node['name']}" if parent else node["name"]
    found = {}
    for child in node.get("children") or []:
        found |= current_sprints(child, today, path)
    dates = node.get("attributes") or {}
    # Sono giorni di calendario scritti come mezzanotte UTC: non vanno convertiti di fuso.
    start, end = (dates.get(k, "")[:10] for k in ("startDate", "finishDate"))
    if not found and start and end and start <= today <= end:
        found[path] = end
    return found


def check_results(policies, statuses):
    """Esito di build e controlli esterni: (stato, nomi dei falliti).

    Lo stato è failed, pending, passed oppure none se la PR non ha controlli.
    Revisori e commenti sono regole, non controlli.
    """
    failed, pending, passed = [], False, False
    for p in policies:
        c, status = p["configuration"], p.get("status")
        type_, settings = c["type"]["id"].lower(), c.get("settings") or {}
        if not c.get("isEnabled", True):
            continue
        if type_ == BUILD_POLICY:
            if status in ("rejected", "broken"):
                failed.append(settings.get("displayName") or "Build")
            elif status == "approved":
                passed = True
            elif status == "running" or (status == "queued" and not settings.get("manualQueueOnly")):
                pending = True  # una build solo manuale può restare in coda per sempre
        elif type_ == STATUS_POLICY and status in ("queued", "running"):
            pending = True
    latest = {}  # lo stesso controllo può pubblicare più esiti: vale l'ultimo
    for s in sorted(statuses, key=lambda s: (s.get("iterationId") or 0, s["id"])):
        latest[s["context"].get("genre"), s["context"]["name"]] = s.get("state")
    for (_, name), state in latest.items():
        if state in ("failed", "error"):
            failed.append(name)
        elif state == "succeeded":
            passed = True
        elif state != "notApplicable":
            pending = True
    state = "failed" if failed else "pending" if pending else "passed" if passed else "none"
    return state, list(dict.fromkeys(failed))


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


class Builder:
    def __init__(self, client, days, now):
        self.c, self.days, self.now = client, days, now
        self.state_cache = {}
        self.warnings = []

    async def load_states(self, items):
        keys = {(w["fields"]["System.TeamProject"], w["fields"]["System.WorkItemType"]) for w in items}
        missing = [k for k in keys if k not in self.state_cache]
        found = await asyncio.gather(*(self.c.states(*k) for k in missing))
        self.state_cache.update(zip(missing, found))

    def state_of(self, w):
        f = w["fields"]
        states = self.state_cache[f["System.TeamProject"], f["System.WorkItemType"]]
        return states.get(f["System.State"], {})

    def brief(self, w):
        f = w["fields"]
        return {
            "id": w["id"],
            "title": f["System.Title"],
            "type": f["System.WorkItemType"],
            "state": f["System.State"],
            "closed": self.state_of(w).get("category") in ("Completed", "Removed"),
            "url": f"{self.c.base}/{quote(f['System.TeamProject'], safe='')}/_workitems/edit/{w['id']}",
        }

    async def sprints(self, projects):
        try:
            roots = await asyncio.gather(*(self.c.iterations(p) for p in projects))
        except AdoError as e:
            self.warnings.append(f"Sprint non caricati: {e}")
            return {}
        today = self.now.date().isoformat()
        return {path: end for root in roots for path, end in current_sprints(root, today).items()}

    async def tasks(self):
        ids = await self.c.my_work_item_ids(MAX_ITEMS)
        if len(ids) >= MAX_ITEMS:
            self.warnings.append(
                f"Hai più di {MAX_ITEMS} attività assegnate: considero solo le più recenti."
            )
        light = await self.c.work_items(ids, BRIEF)
        await self.load_states(light)
        # Uno stato senza categoria resta visibile: meglio una task in più che una nascosta.
        active = [w["id"] for w in light
                  if self.state_of(w).get("category", "InProgress") in GROUPS]
        items, sprints = await asyncio.gather(
            self.c.work_items(active),
            self.sprints({w["fields"]["System.TeamProject"] for w in light if w["id"] in set(active)}),
        )
        out = []
        for w in items:
            f = w["fields"]
            links = links_of(w)
            prs = [int(m[1]) for rel in w.get("relations") or []
                   if (m := PR_LINK.match(unquote(rel["url"])))]
            due = parse(f.get("Microsoft.VSTS.Scheduling.DueDate")
                        or f.get("Microsoft.VSTS.Scheduling.TargetDate"))
            out.append({
                **self.brief(w),
                "project": f["System.TeamProject"],
                "group": GROUPS.get(self.state_of(w).get("category"), "doing"),
                # Il primo livello è il progetto stesso: vuol dire "nessuno sprint".
                "sprint": f.get("System.IterationPath", "").partition("\\")[2].rsplit("\\", 1)[-1],
                "sprintEnd": sprints.get(f.get("System.IterationPath")),  # solo se in corso
                "changed": f["System.ChangedDate"],
                "due": due.astimezone(self.now.tzinfo).date().isoformat() if due else None,
                "parent": next(iter(links.pop("parent")), None),
                "links": links,
                "prs": prs,
            })
        out.sort(key=lambda t: t["changed"], reverse=True)
        return out

    def pr(self, p, me):
        repo = p["repository"]
        project = repo["project"]["name"]
        people = [r for r in p.get("reviewers", []) if not r.get("isContainer")]
        votes = [r.get("vote", 0) for r in p.get("reviewers", [])]
        required = [r.get("vote", 0) for r in p.get("reviewers", []) if r.get("isRequired")]
        if p["status"] != "active":
            status = p["status"]
        elif p.get("mergeStatus") == "conflicts":
            status = "conflicts"
        elif p.get("isDraft"):
            status = "draft"
        elif any(v < 0 for v in votes):
            status = "changes"
        elif any(v >= 5 for v in votes) and all(v >= 5 for v in required):
            status = "approved"
        else:
            status = "waiting"
        return {
            "id": p["pullRequestId"],
            "title": p["title"],
            "status": status,
            "mine": p["createdBy"]["id"] == me["id"],
            "author": p["createdBy"]["displayName"],
            "repo": repo["name"],
            "project": project,
            "target": p["targetRefName"].removeprefix("refs/heads/"),
            "created": p["creationDate"],
            "closed": p.get("closedDate"),
            "blockers": [r["displayName"] for r in people if r.get("vote", 0) < 0],
            "items": [],
            "checks": "none",
            "failed": [],
            "url": f"{self.c.base}/{quote(project, safe='')}/_git/{quote(repo['name'], safe='')}"
                   f"/pullrequest/{p['pullRequestId']}",
        }

    async def checks(self, p):
        try:
            return check_results(*await asyncio.gather(self.c.pr_policies(p), self.c.pr_statuses(p)))
        except AdoError as e:
            warning = f"Controlli delle PR non caricati: {e}"
            if warning not in self.warnings:
                self.warnings.append(warning)
            return "unknown", []

    async def pull_requests(self, me):
        since = self.now - timedelta(days=self.days)
        opened, done, review = await asyncio.gather(
            self.c.pull_requests(creatorId=me["id"], status="active"),
            self.c.pull_requests(creatorId=me["id"], status="completed",
                                 minTime=since.isoformat(), queryTimeRangeType="closed"),
            self.c.pull_requests(reviewerId=me["id"], status="active"),
        )
        done = [p for p in done if parse(p["closedDate"]) >= since]
        review = [
            p for p in review
            if p["createdBy"]["id"] != me["id"] and not p.get("isDraft")
            and any(r["id"] == me["id"] and r.get("vote", 0) == 0 for r in p["reviewers"])
        ]
        mine = opened + done
        linked = await asyncio.gather(*(self.c.pr_work_item_ids(p) for p in mine))
        prs = {p["pullRequestId"]: self.pr(p, me) for p in mine + review}
        for p, ids in zip(mine, linked):
            prs[p["pullRequestId"]]["items"] = ids
        for p, (state, names) in zip(opened, await asyncio.gather(*(self.checks(p) for p in opened))):
            prs[p["pullRequestId"]].update(checks=state, failed=names)
        order = lambda ps, key: [p["pullRequestId"] for p in sorted(ps, key=lambda p: p[key])]
        return prs, {
            "open": order(opened, "creationDate"),
            "done": order(done, "closedDate")[::-1],
            "review": order(review, "creationDate"),
        }

    async def ancestors(self, tasks):
        """Risale l'albero del backlog, un livello alla volta, fino agli elementi senza padre.

        In Azure DevOps ogni elemento ha al massimo un padre. I livelli dipendono dal processo
        (Agile, Scrum, Basic, CMMI o personalizzato), quindi si seguono solo i collegamenti.
        """
        parent = {t["id"]: t["parent"] for t in tasks}
        nodes = {}
        level = {i for i in parent.values() if i} - parent.keys()
        try:
            while level:
                items = await self.c.work_items(level)
                await self.load_states(items)
                parent.update(dict.fromkeys(level))  # anche quelli eliminati o non accessibili
                for w in items:
                    who = w["fields"].get("System.AssignedTo") or {}
                    nodes[w["id"]] = {**self.brief(w), "assignee": who.get("displayName")}
                    parent[w["id"]] = next(iter(links_of(w)["parent"]), None)
                level = {parent[w["id"]] for w in items if parent[w["id"]]} - parent.keys()
        except AdoError as e:
            self.warnings.append(f"Livelli superiori del backlog non caricati: {e}")
        mine = {t["id"] for t in tasks}
        for t in tasks:
            path, i = [], t["parent"]
            while (i in nodes or i in mine) and i not in path and i != t["id"]:
                path.append(i)
                i = parent.get(i)
            t["path"] = path[::-1]  # dalla cima (di solito l'Epic) fino al padre diretto
        return nodes

    async def connect(self, tasks, prs, me):
        """Unisce i collegamenti dichiarati sulle task e sulle PR, nei due versi."""
        by_id = {t["id"]: t for t in tasks}
        for p in prs.values():
            for i in p["items"]:
                if i in by_id and p["id"] not in by_id[i]["prs"]:
                    by_id[i]["prs"].append(p["id"])

        missing = {i for t in tasks for i in t["prs"]} - prs.keys()
        for found in await asyncio.gather(
            *(self.c.pull_request(i) for i in missing), return_exceptions=True
        ):
            if isinstance(found, AdoError):
                continue  # PR eliminata o in un repo non accessibile
            if isinstance(found, BaseException):
                raise found
            prs[found["pullRequestId"]] = self.pr(found, me)
        for t in tasks:
            t["prs"] = [i for i in t["prs"] if i in prs and prs[i]["status"] != "abandoned"]
            for i in t["prs"]:
                if t["id"] not in prs[i]["items"]:
                    prs[i]["items"].append(t["id"])

        wanted = {i for t in tasks for ids in t["links"].values() for i in ids}
        wanted |= {i for p in prs.values() for i in p["items"]}
        try:
            others = await self.c.work_items(wanted, BRIEF)
            await self.load_states(others)
        except AdoError as e:
            self.warnings.append(f"Attività collegate non caricate: {e}")
            others = []
        briefs = {w["id"]: self.brief(w) for w in others}
        for t in tasks:
            t["links"] = {k: [briefs[i] for i in ids if i in briefs]
                          for k, ids in t["links"].items()}
        for p in prs.values():
            p["items"] = [briefs[i] for i in p["items"] if i in briefs]

    def attention(self, tasks, prs, lists):
        out = []

        def add(level, reason, item, kind, turn="me"):
            out.append({"level": level, "reason": reason, "kind": kind, "turn": turn,
                        "label": item.get("type", kind),
                        "id": item["id"], "title": item["title"], "url": item["url"]})

        age = lambda iso: (self.now - parse(iso)).days
        for i in lists["open"]:
            p = prs[i]
            old = age(p["created"])
            problems = []
            if p["status"] == "conflicts":
                problems.append("conflitti da risolvere")
            elif p["status"] == "changes":
                who = ", ".join(p["blockers"])
                problems.append(f"modifiche richieste da {who}" if who else "modifiche richieste")
            if len(p["failed"]) == 1:
                problems.append(f"controllo fallito: {p['failed'][0]}")
            elif p["failed"]:
                problems.append(f"{len(p['failed'])} controlli falliti")
            if problems:
                text = ", ".join(problems)
                add(0, text[0].upper() + text[1:], p, "PR")
            elif p["status"] == "approved":
                add(2, "Approvata, puoi completarla", p, "PR")
            elif p["status"] == "waiting":
                add(1 if old >= PR_OLD_DAYS else 3, f"In review da {plural(old, 'giorno', 'giorni')}"
                    if old else "In review da oggi", p, "PR", "others")
        for i in lists["review"]:
            old = age(prs[i]["created"])
            since = f"da {plural(old, 'giorno', 'giorni')}" if old else "da oggi"
            add(1 if old >= REVIEW_OLD_DAYS else 2,
                f"{prs[i]['author']} aspetta la tua review {since}", prs[i], "PR")
        for t in tasks:
            left = (datetime.fromisoformat(t["due"]).date() - self.now.date()).days if t["due"] else None
            if left is not None and left < 0:
                add(0, f"Scaduta da {plural(-left, 'giorno', 'giorni')}", t, "Item")
            elif left is not None and left <= DUE_SOON_DAYS:
                when = {0: "oggi", 1: "domani"}.get(left, f"tra {left} giorni")
                add(1, f"Scade {when}", t, "Item")
            elif t["group"] == "doing" and not t["links"]["child"] and age(t["changed"]) >= TASK_STALE_DAYS:
                add(1, f"In corso ma ferma da {age(t['changed'])} giorni", t, "Item")
        return sorted(out, key=lambda a: a["level"])

    async def build(self):
        me = await self.c.me()

        async def section(label, coro, empty):
            try:
                return await coro
            except AdoError as e:
                self.warnings.append(f"{label}: {e}")
                return empty

        tasks, (prs, lists) = await asyncio.gather(
            section("Attività non caricate", self.tasks(), []),
            section("Pull request non caricate", self.pull_requests(me),
                    ({}, {"open": [], "done": [], "review": []})),
        )
        nodes, _ = await asyncio.gather(self.ancestors(tasks), self.connect(tasks, prs, me))
        return {
            "user": me["name"],
            "days": self.days,
            "generatedAt": self.now.isoformat(),
            "warnings": self.warnings,
            "attention": self.attention(tasks, prs, lists),
            "tasks": tasks,
            "nodes": nodes,
            "prs": prs,
            **lists,
        }
