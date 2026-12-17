"""After a note on a task that waited for Confirm done, the brief's Now says the note sent it back to its agent
(GitHub issue #36, fix round): the task reads In progress with no link deciding it, which derive words "Moved by
hand", but no hand moved it."""
from tests.test_auth import add_token, bearer
from tests.test_confirm_note import setup, task_read
from tests.test_confirm_note_off import NOTE, seed
from tests.test_runner_queue import owner, queue


SENT_BACK = "Sent back to Builder with your note: Builder has it now"


async def test_after_a_note_now_says_the_task_went_back_to_its_agent(make_app, client_for):
    """The note moved it, not a hand: Now names the note and who holds the task, never "Moved by hand"."""
    app, repo = setup(make_app)
    keys = await seed(repo)
    agent = await add_token(repo, name="builder", scopes="read,write")
    async with client_for(app) as c:
        for name in ("unlinked", "card"):
            await queue(c, keys[name], {"kind": "comment", "text": NOTE})
            t = await task_read(c, keys[name])
            assert (t["status"], t["reason"]) == ("in_progress", SENT_BACK), name
        # other hand-moved tasks keep their line
        r = await c.post(f"/api/tasks/{keys['paper']}/status", json={"status": "in_progress"}, headers=owner())
        assert r.status_code == 200, r.text
        assert (await task_read(c, keys["paper"]))["reason"] == "Moved by hand"
        # moved by hand after the note: the hand's line again
        r = await c.post(f"/api/tasks/{keys['card']}/status", json={"status": "review"}, headers=owner())
        assert r.status_code == 200, r.text
        assert (await task_read(c, keys["card"]))["reason"] == "Moved by hand"
        # the agent reports done again: the confirm's line
        await c.post(f"/api/tasks/{keys['unlinked']}/status", json={"status": "done"}, headers=bearer(agent))
        t = await task_read(c, keys["unlinked"])
        assert t["reason"] == "Done by an agent; waiting for a human to confirm"
        # the board's views keep derive's line (only the task page reads the events)
        epic = (await c.get("/api/epics/DEMO-E1", headers=owner())).json()
        assert {v["key"]: v["reason"] for v in epic["tasks"]}[keys["unlinked"]] == t["reason"]
