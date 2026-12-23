from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from . import __version__
from .contract import IngestRejected, SourceError

CHUNK = 100
# A timeout, a dropped connection (status 0) or a Worker 5xx is retried; a 4xx is not. Repeating an
# ingest is safe: every sync sends the full state and the Worker upserts by external id (D-6181 a).
INGEST_ATTEMPTS = 3
COUNTS = ("accepted", "created", "updated", "skipped_older", "unknown_epic", "linked_task", "auto_tasks",
          "unknown_task", "ask_tasks", "own_tasks", "claims_filed", "claims_elsewhere", "decisions_linked",
          "decision_link_refused", "title_key_links", "follow_ups_placed", "follow_ups_unplaced", "closed_gone",
          "cards_created", "cards_closed")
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
        raise IngestRejected(e.code, e.reason if isinstance(e.reason, str) else "") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise IngestRejected(0, "request failed") from None


class IngestClient:
    def __init__(self, base_url: str, token: str, *, post=None, sleep=time.sleep):
        self.url = base_url.rstrip("/") + "/api/ingest"
        self._token = token
        self._post = post or _urllib_post
        self._sleep = sleep
        self.posts = 0

    def _post_with_retry(self, body: bytes, headers: dict) -> dict:
        for attempt in range(1, INGEST_ATTEMPTS + 1):
            try:
                return self._post(self.url, body, headers)
            except IngestRejected as e:
                if not (e.status == 0 or e.status >= 500) or attempt == INGEST_ATTEMPTS:
                    raise
            self._sleep(2 ** (attempt - 1))
        raise AssertionError("unreachable")

    def send(self, source: str, items, *, lead=None, still_open: list[str] | None = None) -> dict:
        """Post items in chunks. `lead` (the hermes-threads standing row, #43) leads every chunk, so each request
        can place its follow-ups; `still_open` (a full listing) rides on the last chunk only, after every item of
        the run is stored. With a lead, a run with no other item still posts it."""
        totals = {k: 0 for k in COUNTS}
        items = list(items)
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json",
                   "User-Agent": USER_AGENT}
        size = CHUNK - 1 if lead is not None else CHUNK
        starts = list(range(0, len(items), size)) or ([0] if lead is not None else [])
        for n, i in enumerate(starts):
            chunk = ([lead] if lead is not None else []) + items[i:i + size]
            payload: dict = {"source": source, "items": [it.to_payload() for it in chunk]}
            if still_open is not None and n == len(starts) - 1:
                payload["still_open"] = still_open
            body = json.dumps(payload).encode()
            res = self._post_with_retry(body, headers)
            self.posts += 1
            for k in COUNTS:
                totals[k] += int(res.get(k, 0))
        return totals

    def send_contexts(self, source: str, contexts) -> int:
        """Project contexts (the wiki leg, issue #42) ride on /api/ingest with no items; returns how many the
        Worker stored."""
        stored = 0
        contexts = list(contexts)
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json",
                   "User-Agent": USER_AGENT}
        for i in range(0, len(contexts), CHUNK):
            body = json.dumps({"source": source, "items": [], "contexts": contexts[i:i + CHUNK]}).encode()
            res = self._post_with_retry(body, headers)
            self.posts += 1
            stored += int(res.get("contexts", 0))
        return stored
