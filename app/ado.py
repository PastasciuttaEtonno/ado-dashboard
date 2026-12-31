"""Client in sola lettura per le API REST di Azure DevOps Services."""
import asyncio
from urllib.parse import quote

import httpx

API = "7.1"


class AdoError(Exception):
    """Errore con un messaggio già adatto all'utente."""


class AdoAuthError(AdoError):
    pass


class AdoClient:
    def __init__(self, http: httpx.AsyncClient, org: str):
        self.http = http
        self.base = f"https://dev.azure.com/{quote(org)}"
        self._slots = asyncio.Semaphore(8)

    async def _call(self, method, path, params=None, json=None, version=API):
        params = {**(params or {}), "api-version": version}
        try:
            async with self._slots:
                r = await self.http.request(
                    method, f"{self.base}/{path}", params=params, json=json
                )
        except httpx.HTTPError as e:
            raise AdoError(f"Azure DevOps non risponde ({type(e).__name__}).") from e
        # Con un token non valido Azure DevOps può rispondere 203 o 302 verso il login.
        if r.status_code in (203, 302, 401):
            raise AdoAuthError(
                "Token non valido, scaduto o senza i permessi Work Items (Read), Code (Read) e "
                "Project and Team (Read). Creane uno nuovo e aggiorna ADO_PAT nel file .env."
            )
        if r.status_code == 403:
            raise AdoError(
                "Il token non ha i permessi necessari: servono Work Items (Read), "
                "Code (Read) e Project and Team (Read)."
            )
        if r.status_code == 429:
            raise AdoError("Troppe richieste ad Azure DevOps. Riprova tra qualche minuto.")
        if r.is_error:
            try:
                detail = r.json().get("message", "")
            except (ValueError, AttributeError):
                detail = ""
            raise AdoError(f"Azure DevOps ha risposto {r.status_code}. {detail}".strip())
        try:
            return r.json()
        except ValueError as e:
            raise AdoError("Risposta inattesa da Azure DevOps.") from e

    async def me(self):
        data = await self._call("GET", "_apis/connectionData", version="7.1-preview.1")
        user = data["authenticatedUser"]
        name = user.get("customDisplayName") or user.get("providerDisplayName") or ""
        if name == "Anonymous":
            raise AdoAuthError("Token non riconosciuto. Controlla ADO_PAT nel file .env.")
        return {"id": user["id"], "name": name}

    # --- Work item ---

    async def my_work_item_ids(self, limit):
        query = (
            "SELECT [System.Id] FROM WorkItems WHERE [System.AssignedTo] = @Me "
            "ORDER BY [System.ChangedDate] DESC"
        )
        data = await self._call("POST", "_apis/wit/wiql", {"$top": limit}, {"query": query})
        return [w["id"] for w in data["workItems"]]

    async def work_items(self, ids, fields=None):
        """Dettagli a blocchi di 200. Senza `fields` include anche le relazioni."""
        ids = list(ids)
        extra = {"fields": fields} if fields else {"$expand": "Relations"}
        pages = await asyncio.gather(*(
            self._call("POST", "_apis/wit/workitemsbatch",
                       json={"ids": ids[i:i + 200], "errorPolicy": "Omit", **extra})
            for i in range(0, len(ids), 200)
        ))
        return [w for page in pages for w in page["value"] if w]

    async def work_item(self, id_):
        """Un solo elemento con tutti i campi: chiedere un campo assente nel processo darebbe errore."""
        return await self._call("GET", f"_apis/wit/workitems/{id_}")

    async def states(self, project, wi_type):
        path = f"{quote(project, safe='')}/_apis/wit/workitemtypes/{quote(wi_type, safe='')}/states"
        data = await self._call("GET", path)
        return {s["name"]: s for s in data["value"]}

    async def iterations(self, project):
        """L'albero degli sprint del progetto, con le date."""
        return await self._call(
            "GET", f"{quote(project, safe='')}/_apis/wit/classificationnodes/Iterations", {"$depth": 10}
        )

    # --- Pull request ---

    async def _pr_pages(self, prefix, criteria):
        out = []
        while True:
            page = (await self._call(
                "GET", f"{prefix}_apis/git/pullrequests",
                {**criteria, "$top": 100, "$skip": len(out)},
            ))["value"]
            out += page
            if len(page) < 100 or len(out) >= 2000:
                return out

    async def pull_requests(self, **criteria):
        criteria = {f"searchCriteria.{k}": v for k, v in criteria.items()}
        try:
            return await self._pr_pages("", criteria)
        except AdoAuthError:
            raise
        except AdoError:
            # La ricerca su tutta l'organizzazione non è disponibile: un progetto alla volta.
            data = await self._call("GET", "_apis/projects", {"$top": 1000})
            pages = await asyncio.gather(*(
                self._pr_pages(f"{quote(p['id'])}/", criteria) for p in data["value"]
            ))
            return [pr for page in pages for pr in page]

    async def pull_request(self, pr_id):
        return await self._call("GET", f"_apis/git/pullrequests/{pr_id}")

    async def pr_work_item_ids(self, pr):
        repo = pr["repository"]
        data = await self._call(
            "GET",
            f"{quote(repo['project']['id'])}/_apis/git/repositories/{quote(repo['id'])}"
            f"/pullRequests/{pr['pullRequestId']}/workitems",
        )
        return [int(w["id"]) for w in data["value"]]

    async def pr_policies(self, pr):
        """Le regole del branch valutate sulla PR (build di verifica, revisori, ...)."""
        project = pr["repository"]["project"]["id"]
        data = await self._call(
            "GET", f"{quote(project)}/_apis/policy/evaluations",
            {"artifactId": f"vstfs:///CodeReview/CodeReviewId/{project}/{pr['pullRequestId']}"},
            version="7.1-preview.1",
        )
        return data["value"]

    async def pr_statuses(self, pr):
        """Gli esiti pubblicati sulla PR da servizi esterni (per esempio analisi del codice)."""
        repo = pr["repository"]
        data = await self._call(
            "GET",
            f"{quote(repo['project']['id'])}/_apis/git/repositories/{quote(repo['id'])}"
            f"/pullRequests/{pr['pullRequestId']}/statuses",
        )
        return data["value"]
