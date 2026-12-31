"""Finto Azure DevOps: risponde agli stessi URL delle API vere, con dati inventati.

Così la modalità demo passa dallo stesso codice usato con un'organizzazione reale.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import httpx

ME = {"id": "me", "displayName": "Utente demo"}
ANNA = {"id": "anna", "displayName": "Anna Conti"}
LUCA = {"id": "luca", "displayName": "Luca Ferri"}
STATES = [("New", "Proposed"), ("Active", "InProgress"), ("Resolved", "Resolved"),
          ("Closed", "Completed"), ("Removed", "Removed")]

# id, tipo, titolo, stato, assegnata a me, giorni dall'ultima modifica, scadenza tra N giorni, padre
ITEMS = [
    (380, "Epic", "Pagamenti senza carta", "Active", True, 21, None, None),
    (385, "Feature", "Bonifici", "Active", True, 9, None, 380),
    (400, "User Story", "Pagamenti con bonifico istantaneo", "Active", True, 2, None, 385),
    (381, "Epic", "Account cliente", "Active", False, 15, None, None),
    (386, "Feature", "Profilo", "Active", False, 6, None, 381),
    (401, "User Story", "Nuova area profilo", "Active", False, 4, None, 386),
    (405, "User Story", "Ricevuta del bonifico in PDF", "New", True, 7, None, 385),
    (412, "Task", "Validare IBAN prima dell'invio", "Active", True, 0, 2, 400),
    (415, "Bug", "Doppio addebito se si ricarica la pagina", "Active", True, 1, -1, 400),
    (418, "Task", "Esporre lo storico pagamenti via API", "Resolved", True, 2, None, 400),
    (421, "Task", "Upload della foto profilo", "Active", True, 13, None, 401),
    (425, "Task", "Aggiornare le pipeline a Node 22", "New", True, 3, None, None),
    (427, "Task", "Testo della mail di conferma bonifico", "New", True, 5, 9, 400),
    (430, "Bug", "Avatar tagliato su schermi piccoli", "New", True, 6, None, 386),
    (390, "Task", "Migrare i log al nuovo formato", "Closed", True, 8, None, None),
    (391, "Task", "Limite di tentativi al login", "Closed", True, 5, None, None),
    (440, "Task", "Scrivere i test sull'IBAN estero", "Closed", False, 3, None, 412),
    (441, "Task", "Messaggi d'errore IBAN tradotti", "Active", False, 1, None, 412),
]
# Le attività non elencate sono nello sprint in corso (14); None = nessuno sprint.
SPRINTS = {380: None, 381: None, 385: None, 386: None, 405: 15, 425: 15, 430: 15}
# id, titolo, repo, autore, aperta N giorni fa, chiusa N giorni fa, merge, bozza, voti, task
PRS = [
    (871, "Valida IBAN lato server", "payments-api", ME, 6, None, "succeeded", False, [(ANNA, 0)], [412]),
    (874, "Form bonifico: controllo IBAN", "web-app", ME, 2, None, "succeeded", False, [(LUCA, 10)], [412]),
    (876, "Chiave di idempotenza sugli addebiti", "payments-api", ME, 1, None, "conflicts", False, [(ANNA, 0)], [415]),
    (868, "Endpoint storico pagamenti", "payments-api", ME, 4, None, "succeeded", False, [(LUCA, -5)], [418]),
    (879, "Prova con cache dei moduli", "infra", ME, 1, None, "succeeded", True, [], []),
    (881, "Aggiorna i prezzi ogni ora", "web-app", ME, 0, None, "succeeded", False, [(LUCA, 0)], [427]),
    (860, "Limite di tentativi al login", "web-app", ME, 9, 5, "succeeded", False, [(ANNA, 10)], [391]),
    (855, "Log in formato JSON", "payments-api", ME, 12, 8, "succeeded", False, [(LUCA, 10)], [390]),
    (851, "Ritenta le chiamate alla banca", "payments-api", ME, 13, 11, "succeeded", False, [(LUCA, 10)], []),
    (846, "Rimuovi librerie non usate", "web-app", ME, 11, 10, "succeeded", False, [(ANNA, 5)], []),
    (832, "Avvisi sullo spazio disco", "infra", ME, 24, 20, "succeeded", False, [(LUCA, 10)], []),
    (820, "Pagina impostazioni", "web-app", ME, 33, 26, "succeeded", False, [(ANNA, 10)], []),
    (790, "Backup notturno del database", "infra", ME, 62, 57, "succeeded", False, [(ANNA, 10)], []),
    (771, "Riconciliazione dei pagamenti", "payments-api", ME, 80, 71, "succeeded", False, [(LUCA, 10)], []),
    (873, "Ritaglio dell'avatar lato client", "web-app", ANNA, 4, None, "succeeded", False, [(ME, 0)], [421]),
    (877, "Rotazione dei certificati", "infra", LUCA, 1, None, "succeeded", False, [(ME, 0)], []),
]

# PR con una build o un controllo esterno fallito
FAILED_BUILD = {881: "Test web-app", 868: "Test payments-api"}
FAILED_STATUS = {868: "copertura"}

D, R, A = "System.Description", "Microsoft.VSTS.TCM.ReproSteps", "Microsoft.VSTS.Common.AcceptanceCriteria"
TEXTS = {
    380: {D: "<div>Permettere ai clienti di pagare senza carta, partendo dal bonifico istantaneo.</div>"},
    400: {D: "<div>Come cliente voglio pagare con bonifico istantaneo, così l'ordine parte subito.</div>",
          A: "<ul><li>Il pagamento è confermato entro 10 secondi</li><li>Se la banca non risponde, l'ordine resta "
             "in attesa</li><li>Il cliente riceve una mail di conferma</li></ul>"},
    412: {D: "<div>Oggi un IBAN sbagliato arriva fino alla banca e torna indietro dopo ore.</div><div><br></div>"
             "<div>Controllare l'IBAN <b>prima</b> dell'invio, sia nel form sia nel server:</div>"
             "<ul><li>lunghezza corretta per il paese</li><li>cifre di controllo valide</li><li>spazi e minuscole "
             "accettati e normalizzati</li><li>paesi fuori dall'area SEPA rifiutati</li></ul>"
             "<div>Il controllo del server è quello che conta: il form serve solo ad avvisare prima.</div>"
             "<div>Gli IBAN di prova sono nella pagina del progetto.</div>",
          A: "<ol><li>Con un IBAN non valido il bonifico non parte</li><li>L'errore indica cosa correggere</li>"
             "<li>I test coprono almeno cinque paesi</li></ol>"},
    415: {R: "<ol><li>Apri il riepilogo dell'ordine e conferma il pagamento</li><li>Ricarica la pagina prima della "
             "conferma</li><li>Controlla l'estratto conto: ci sono due addebiti</li></ol><div><img src='x'></div>"
             "<div>Atteso: un solo addebito.</div>"},
    421: {D: "<p>Il cliente può caricare una foto JPG o PNG fino a 5 MB dal proprio profilo.</p>"},
}


def demo_transport():
    now = datetime.now(timezone.utc)
    ago = lambda d: (now - timedelta(days=d, hours=1)).isoformat()

    def item(row, relations):
        id_, kind, title, state, mine, changed, due, parent = row
        sprint = SPRINTS.get(id_, 14)
        fields = {
            "System.Id": id_, "System.Title": title, "System.TeamProject": "Negozio online",
            "System.WorkItemType": kind, "System.State": state, "System.ChangedDate": ago(changed),
            "System.AssignedTo": ME if mine else ANNA,
            "System.IterationPath": "Negozio online" + (f"\\Sprint {sprint}" if sprint else ""),
        }
        if due is not None:
            fields["Microsoft.VSTS.Scheduling.DueDate"] = (now + timedelta(days=due)).isoformat()
        out = {"id": id_, "fields": fields}
        if relations:
            wi = "https://dev.azure.com/demo/_apis/wit/workItems/"
            rels = [{"rel": "System.LinkTypes.Hierarchy-Reverse", "url": f"{wi}{parent}"}] if parent else []
            rels += [{"rel": "System.LinkTypes.Hierarchy-Forward", "url": f"{wi}{r[0]}"}
                     for r in ITEMS if r[7] == id_]
            rels += [{"rel": "ArtifactLink", "url": f"vstfs:///Git/PullRequestId/p1%2F{p[2]}%2F{p[0]}"}
                     for p in PRS if id_ in p[9]]
            out["relations"] = rels
        return out

    def pull(row):
        id_, title, repo, author, opened, closed, merge, draft, votes, _ = row
        out = {
            "pullRequestId": id_, "title": title, "createdBy": author, "isDraft": draft,
            "status": "active" if closed is None else "completed", "mergeStatus": merge,
            "creationDate": ago(opened), "targetRefName": "refs/heads/main",
            "repository": {"id": repo, "name": repo, "project": {"id": "p1", "name": "Negozio online"}},
            "reviewers": [{**who, "vote": v} for who, v in votes],
        }
        if closed is not None:
            out["closedDate"] = ago(closed)
        return out

    def handle(request):
        path = unquote(request.url.path).removeprefix("/demo/")
        q = request.url.params
        body = json.loads(request.content) if request.content else {}
        value = None
        if path == "_apis/connectionData":
            return httpx.Response(200, json={
                "authenticatedUser": {"id": "me", "providerDisplayName": ME["displayName"]}})
        if path == "_apis/wit/wiql":
            return httpx.Response(200, json={"workItems": [{"id": r[0]} for r in ITEMS if r[4]]})
        if path == "_apis/wit/workitemsbatch":
            value = [item(r, "$expand" in body) for r in ITEMS if r[0] in body["ids"]]
        elif m := re.fullmatch(r"_apis/wit/workitems/(\d+)", path):
            row = next((r for r in ITEMS if r[0] == int(m[1])), None)
            if row:
                out = item(row, False)
                out["fields"] |= TEXTS.get(row[0], {})
                return httpx.Response(200, json=out)
        elif path.endswith("/classificationnodes/Iterations"):
            day = lambda d: (now + timedelta(days=d)).strftime("%Y-%m-%dT00:00:00Z")
            return httpx.Response(200, json={"name": "Negozio online", "children": [
                {"name": f"Sprint {n}", "attributes": {"startDate": day(a), "finishDate": day(b)}}
                for n, a, b in [(13, -21, -8), (14, -7, 6), (15, 7, 20)]]})
        elif path.endswith("/states"):
            value = [{"name": n, "category": c} for n, c in STATES]
        elif path == "_apis/git/pullrequests":
            creator, reviewer = q.get("searchCriteria.creatorId"), q.get("searchCriteria.reviewerId")
            value = [
                p for p in map(pull, PRS)
                if p["status"] == q["searchCriteria.status"]
                and (not creator or p["createdBy"]["id"] == creator)
                and (not reviewer or any(r["id"] == reviewer for r in p["reviewers"]))
            ]
        elif path.endswith("/_apis/policy/evaluations"):
            id_ = int(q["artifactId"].rsplit("/", 1)[1])
            rule = lambda type_, status, name=None: {"status": status, "configuration": {
                "isEnabled": True, "type": {"id": type_}, "settings": {"displayName": name}}}
            value = [rule("0609b952-1397-4640-95ec-e00a01b2c241",
                          "rejected" if id_ in FAILED_BUILD else "approved", FAILED_BUILD.get(id_, "Test")),
                     rule("fa4e907d-c16b-4a4c-9dfa-4906e5d171dd", "rejected")]  # revisori mancanti
        elif m := re.search(r"/pullRequests/(\d+)/statuses$", path):
            value = [{"id": 1, "state": "failed", "context": {"name": FAILED_STATUS[int(m[1])], "genre": "qualita"}}
                     ] if int(m[1]) in FAILED_STATUS else []
        elif m := re.search(r"/pullRequests/(\d+)/workitems$", path):
            value = [{"id": str(i)} for p in PRS if p[0] == int(m[1]) for i in p[9]]
        elif m := re.fullmatch(r"_apis/git/pullrequests/(\d+)", path):
            return httpx.Response(200, json=next(pull(p) for p in PRS if p[0] == int(m[1])))
        if value is None:
            return httpx.Response(404, json={"message": f"Percorso demo sconosciuto: {path}"})
        return httpx.Response(200, json={"value": value})

    return httpx.MockTransport(handle)
