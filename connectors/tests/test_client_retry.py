import pytest

from loopboard_connectors.client import INGEST_ATTEMPTS, IngestClient
from loopboard_connectors.contract import IngestRejected


class Flaky:
    """Fails with the given statuses in order, then answers."""

    def __init__(self, *statuses):
        self.statuses = list(statuses)
        self.calls = 0

    def __call__(self, url, body, headers):
        self.calls += 1
        if self.statuses:
            raise IngestRejected(self.statuses.pop(0), "x")
        return {"accepted": 1, "created": 1}


class Item:
    def to_payload(self):
        return {"external_id": "a"}


def client(post, slept):
    return IngestClient("https://lb.example.test/", "lb_t", post=post, sleep=slept.append)


def test_ingest_retries_a_dropped_connection_then_succeeds():
    post, slept = Flaky(0, 0), []
    totals = client(post, slept).send("kanban", [Item()])
    assert post.calls == 3 and slept == [1, 2]
    assert totals["accepted"] == 1


def test_ingest_retries_a_worker_5xx():
    post, slept = Flaky(503), []
    client(post, slept).send("kanban", [Item()])
    assert post.calls == 2 and slept == [1]


def test_ingest_gives_up_after_the_last_attempt():
    post, slept = Flaky(*([0] * INGEST_ATTEMPTS)), []
    with pytest.raises(IngestRejected) as e:
        client(post, slept).send("kanban", [Item()])
    assert e.value.status == 0 and post.calls == INGEST_ATTEMPTS == 3


def test_ingest_never_retries_a_4xx():
    for status in (401, 403, 422):
        post, slept = Flaky(status), []
        with pytest.raises(IngestRejected) as e:
            client(post, slept).send("kanban", [Item()])
        assert e.value.status == status and post.calls == 1 and slept == []
