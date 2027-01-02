from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from . import __version__
from .contract import IngestRejected, SourceError

CHUNK = 100
SWITCH_CHUNK = 10  # lists of switches per request: each holds a repo's whole list
# A timeout, a dropped connection (status 0) or a Worker 5xx is retried; a 4xx is not. Repeating an
# ingest is safe: every sync sends the full state and the Worker upserts by external id (D-6181 a).
INGEST_ATTEMPTS = 3
REFUSED = 422  # the request's content is not accepted: with several records in it, one of them may be at fault
REFUSED_MAX = 20  # records one run may leave out this way; more means the source or the format is wrong, not a record
COUNTS = ("accepted", "created", "updated", "skipped_older", "unknown_epic", "linked_task", "auto_tasks",
          "unknown_task", "ask_tasks", "own_tasks", "claims_filed", "claims_elsewhere", "decisions_linked",
          "decision_link_refused", "title_key_links", "follow_ups_placed", "follow_ups_unplaced", "closed_gone",
          "cards_created", "cards_closed", "records_moved")
# A real User-Agent: Cloudflare's Browser Integrity Check rejects the default Python-urllib one (error 1010).
USER_AGENT = f"loopboard-connectors/{__version__} (+https://github.com/satriachandrayw/loopboard)"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # a redirect surfaces as HTTPError; the token is never forwarded


_OPENER = urllib.request.build_opener(_NoRedirect)


def _urllib_post(url: str, body: bytes, headers: dict) -> dict:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with _OPENER.open(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = _refusal(e) if e.code == REFUSED else ""
        raise IngestRejected(e.code, e.reason if isinstance(e.reason, str) else "", detail) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise IngestRejected(0, "request failed") from None


def _refusal(e) -> str:
    """Why the server refused a request, from its 422 body: its own sentence, or the first field at fault."""
    try:
        detail = json.loads(e.read(65536))["detail"]
        if isinstance(detail, list):
            field = ".".join(str(p) for p in detail[0]["loc"][3:])  # after body, items, <n>
            return f"{field}: {detail[0]['msg']}" if field else str(detail[0]["msg"])
        return detail if isinstance(detail, str) else ""
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return ""


class IngestClient:
    def __init__(self, base_url: str, token: str, *, post=None, sleep=time.sleep):
        self.url = base_url.rstrip("/") + "/api/ingest"
        self._token = token
        self._post = post or _urllib_post
        self._sleep = sleep
        self.posts = 0
        # The ids of the pieces of work sent that have a task on the board, as it said; None: it did not say (an older Worker).
        self.on_task: set[str] | None = None

    def ask(self, source: str) -> set[str] | None:
        """What the board says of tasks before anything is sent (`on_task`): an empty set, or None from an older Worker."""
        res = self._post_with_retry(json.dumps({"source": source, "items": []}).encode(), self._headers())
        if isinstance(res.get("on_task"), list):
            self.on_task = set(res["on_task"])
        return self.on_task

    def last_good(self, source: str) -> tuple[bool, int | None]:
        """(whether the board says it, when the source's last good run was or None for never). An older Worker does not."""
        res = self._post_with_retry(json.dumps({"source": source, "items": []}).encode(), self._headers())
        at = res.get("last_good_at")
        return "last_good_at" in res, at if isinstance(at, int) else None

    def held(self, source: str) -> set[str] | None:
        """The changes of a source the board holds as open or as waiting for a release. None from an older Worker."""
        res = self._post_with_retry(json.dumps({"source": source, "items": []}).encode(), self._headers())
        return set(res["not_live"]) if isinstance(res.get("not_live"), list) else None

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json", "User-Agent": USER_AGENT}

    def _post_with_retry(self, body: bytes, headers: dict) -> dict:
        for attempt in range(1, INGEST_ATTEMPTS + 1):
            try:
                return self._post(self.url, body, headers)
            except IngestRejected as e:
                if not (e.status == 0 or e.status >= 500) or attempt == INGEST_ATTEMPTS:
                    raise
            self._sleep(2 ** (attempt - 1))
        raise AssertionError("unreachable")

    def _each(self, rows: list, post, name, skips) -> None:
        """Post `rows`, halving a refused request until the record at fault stands alone. That one is skipped and
        every other one arrives, in the same order."""
        try:
            post(rows)
        except IngestRejected as e:
            if e.status != REFUSED or skips is None or not rows:
                raise
            if len(rows) == 1:
                skips.refuse(name(rows[0]), e)
                if len(skips.refused) > REFUSED_MAX:
                    raise
                return
            half = len(rows) // 2
            self._each(rows[:half], post, name, skips)
            self._each(rows[half:], post, name, skips)

    def send(self, source: str, items, *, lead=None, still_open: list[str] | None = None, skips=None, later=()) -> dict:
        """Post items in chunks. `lead` (the hermes-threads standing row, #43) leads every chunk, so each request
        can place its follow-ups; `still_open` (a full listing) rides on the last chunk only, after every item of
        the run is stored. With a lead, a run with no other item still posts it.

        With `skips` (runs.Skips), a record the Worker refuses (422) is noted there and the rest arrive; when none
        arrives, the refusal is raised. A run that skipped anything never sends `still_open`: a skipped record would
        be closed as missing.

        `later` holds rounds of items sent once more after the rest, each with its next lines. A round never carries
        a record that was refused before it."""
        totals = {k: 0 for k in COUNTS}
        items = list(items)
        headers = self._headers()
        size = CHUNK - 1 if lead is not None else CHUNK
        starts = list(range(0, len(items), size)) or ([0] if lead is not None else [])

        def name(it) -> str:
            return it.external_id

        def post(rows, still=None) -> None:
            chunk = ([lead] if lead is not None else []) + rows
            payload: dict = {"source": source, "items": [it.to_payload() for it in chunk]}
            if still is not None:
                payload["still_open"] = still
            res = self._post_with_retry(json.dumps(payload).encode(), headers)
            self.posts += 1
            for k in COUNTS:
                totals[k] += int(res.get(k, 0))
            if isinstance(res.get("on_task"), list):
                self.on_task = (self.on_task or set()) | set(res["on_task"])

        for n, i in enumerate(starts):
            rows = items[i:i + size]
            if still_open is None or n < len(starts) - 1 or skips:
                self._each(rows, post, name, skips)
                continue
            try:
                post(rows, still_open)
            except IngestRejected as e:
                if e.status != REFUSED or skips is None or not rows:
                    raise
                self._each(rows, post, name, skips)
                if not skips:  # every record arrived: the list goes on its own, or the run fails
                    post([], still_open)
        for rows in later:
            for i in range(0, len(rows), size):
                if chunk := [r for r in rows[i:i + size] if skips is None or name(r) not in skips.refused]:
                    self._each(chunk, post, name, skips)
        self._some_arrived(items, skips)
        return totals

    @staticmethod
    def _some_arrived(rows, skips) -> None:
        if rows and skips is not None and len(skips.refused) >= len(rows):
            raise IngestRejected(REFUSED, "every record was refused", skips.reasons[sorted(skips.refused)[0]])

    def send_contexts(self, source: str, contexts, *, skips=None) -> int:
        """Project contexts (the wiki leg, issue #42) ride on /api/ingest with no items; returns how many the
        Worker stored."""
        stored = 0
        contexts = list(contexts)
        headers = self._headers()

        def post(rows) -> None:
            nonlocal stored
            body = json.dumps({"source": source, "items": [], "contexts": rows}).encode()
            res = self._post_with_retry(body, headers)
            self.posts += 1
            stored += int(res.get("contexts", 0))

        for i in range(0, len(contexts), CHUNK):
            self._each(contexts[i:i + CHUNK], post, lambda c: c["project_key"], skips)
        self._some_arrived(contexts, skips)
        return stored

    def send_switches(self, source: str, reports: list[dict], *, repos: list[str], skips) -> None:
        """Each repo's switches (switches.py) ride on /api/ingest with no items. `repos` names every repo that has a list in the
        config: the board drops the list of any other. A report the Worker refuses is noted in `skips`; the others arrive."""
        headers = self._headers()

        def post(rows) -> None:
            body = json.dumps({"source": source, "items": [], "switches": {"repos": repos, "reports": rows}}).encode()
            self._post_with_retry(body, headers)
            self.posts += 1

        for i in range(0, len(reports), SWITCH_CHUNK) or [0]:
            self._each(reports[i:i + SWITCH_CHUNK], post, lambda r: f"{r['repo']} list of switches", skips)
