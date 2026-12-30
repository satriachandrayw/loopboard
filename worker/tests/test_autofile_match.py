"""Auto-filing matcher, pure functions (docs/design-auto-filing.md)."""
import json

from loopboard import autofile_match as m

NOW = 1_800_000_000
DAY = 86400


def task(id, summary, *, project=1, epic=None, key=None, status="todo", question=None, refs=(), created=NOW - DAY):
    return {"id": id, "project_id": project, "epic_id": epic, "key": key or f"DEMO-{id}", "summary": summary,
            "refs": json.dumps(list(refs)), "status": status, "question": question, "created_at": created}


def item(id, title, *, project=1, task_id=None, filing=None, source="github", ext=None, cat="review",
         merged=None, live=None, last=NOW, branch=None, closes=None):
    return {"id": id, "source": source, "external_id": ext or f"acme/app#{id}", "project_id": project,
            "task_id": task_id, "filing": filing or ("standalone" if task_id else "unfiled"), "title": title,
            "status_category": cat, "merged_at": merged, "live_at": live, "last_activity_at": last,
            "branch": branch, "closes": json.dumps(closes) if closes is not None else None}


def epic(id, title, *, project=1, board="todo", manual="todo", key=None):
    return {"id": id, "project_id": project, "key": key or f"DEMO-E{id}", "title": title, "goal": None,
            "manual_column": manual, "board_column": board}


# A project with an ERP epic and filler work, so common words carry little weight.
FILLER = ["Item pages batch 2: quote-led items", "Solution pages batch 1: material jobs",
          "Footer links to the area pages", "Blog post on bike rental prices", "Hero photo shows the signboard",
          "Admin leads area backed by the database", "Share cards and maps landing page"]


def project_rows():
    tasks = [task(i + 1, s) for i, s in enumerate(FILLER)]
    erp = ["Build ERP plan 1: staff role, users screen", "Write ERP plan 2: products, stock, customers",
           "ERP order detail keeps the success message", "Run ERP launch: owner walk-through"]
    tasks += [task(20 + i, s, epic=50) for i, s in enumerate(erp)]
    tasks.append(task(17, "Demo ERP: screens keep header and filters while loading (unit C)", key="DEMO-17"))
    epics = [epic(50, "ERP inside the admin portal"), epic(51, "Item-page batch 3 and blog", board="canceled",
                                                          manual="canceled")]
    return tasks, epics


def matches(items, tasks):
    return m.match_items(items, tasks)


def test_reloading_pr_files_to_its_task_only():
    tasks, _ = project_rows()
    pr = item(100, "ERP screens keep header and filters while reloading (loading audit unit C)")
    out = matches([pr], tasks)[100]
    assert out[0].target_id == 17 and out[0].sure
    assert out[0].score >= m.ITEM_SURE
    assert all(not x.sure for x in out[1:])
    assert any("header" in r for r in out[0].reasons)


def test_never_across_projects():
    tasks, _ = project_rows()
    other = item(100, "ERP screens keep header and filters while reloading (loading audit unit C)", project=2)
    assert matches([other], tasks) == {}


def test_two_near_twins_are_suggested_not_filed():
    tasks = [task(1, "Checkout page shows the voucher field"), task(2, "Checkout page shows the voucher field again"),
             *[task(10 + i, s) for i, s in enumerate(FILLER)]]
    out = matches([item(100, "Checkout page shows the voucher field")], tasks)[100]
    assert {x.target_id for x in out} >= {1, 2}
    assert not any(x.sure for x in out)


def test_different_label_value_is_never_sure():
    tasks = [task(1, "Meta ad angle A pusaran: rebuild the standing hair rig"),
             *[task(10 + i, s) for i, s in enumerate(FILLER)]]
    out = matches([item(100, "Meta ad angle B whole look: rebuild the standing hair rig")], tasks)[100]
    assert out[0].target_id == 1 and not out[0].sure
    assert "different angle" in out[0].reasons


def test_branch_naming_a_task_key_is_sure():
    tasks, _ = project_rows()
    out = matches([item(100, "Tidy up", branch="feat/demo-17-loading")], tasks)[100]
    assert (out[0].target_id, out[0].sure, out[0].score) == (17, True, 1.0)
    assert "branch names DEMO-17" in out[0].reasons


def test_branch_naming_a_task_ref_is_sure():
    tasks = [task(1, "Something", refs=["OPS-88"]), task(2, "Other")]
    out = matches([item(100, "Tidy up", branch="fix/ops-88-retry")], tasks)[100]
    assert (out[0].target_id, out[0].sure) == (1, True)


def test_two_exact_links_file_nothing():
    tasks = [task(1, "Something", refs=["OPS-88"]), task(2, "Other", refs=["OPS-89"])]
    out = matches([item(100, "Tidy up", branch="fix/ops-88-and-ops-89")], tasks)[100]
    assert sorted(x.target_id for x in out) == [1, 2]
    assert not any(x.sure for x in out) and {x.score for x in out} == {m.SEVERAL_EXACT_SCORE}


def test_closing_a_filed_issue_is_sure():
    tasks = [task(1, "Something"), task(2, "Other")]
    issue = item(7, "Bug report", source="github-issues", ext="acme/app#12", task_id=2)
    out = matches([issue, item(100, "Unrelated words", closes=[12])], tasks)[100]
    assert (out[0].target_id, out[0].sure) == (2, True)
    assert "closes acme/app#12" in out[0].reasons


TITLE = "ERP screens keep header and filters while reloading (loading audit unit C)"


def orca(id, title, issue=None, **over):
    return {**item(id, title, source="orca", ext=f"bot#{id}", cat="todo", **over), "issue_ref": issue}


def request(id, title, n, **over):
    return item(id, title, source="github-issues", ext=f"acme/app#{n}", cat="todo", **over)


def test_words_alone_only_suggest_a_task_of_another_issue():
    """GitHub issue #112. The task's issue is known by the issue itself, by an item that links it, or by a change that closes it."""
    tasks, _ = project_rows()
    for on_task in (request(90, "Other", 3, task_id=17), orca(90, "Other", "acme/app#3", task_id=17), item(90, "Other", task_id=17, closes=[3])):
        for mine in (orca(100, TITLE, "acme/app#4"), request(100, TITLE, 4), item(100, TITLE, closes=[4])):
            best = matches([on_task, mine], tasks)[100][0]
            assert (best.target_id, best.sure) == (17, False) and "the task belongs to another issue" in best.reasons
        # The same issue, or a record that is of no issue at all: as before.
        for mine in (orca(100, TITLE, "acme/app#3"), item(100, TITLE), orca(100, TITLE)):
            best = matches([on_task, mine], tasks)[100][0]
            assert (best.target_id, best.sure) == (17, True)


def test_an_exact_link_still_files_on_a_task_of_another_issue_or_epic():
    tasks, _ = project_rows()
    pr = item(100, "tidy up", branch="feat/demo-17-loading", closes=[4])
    best = m.match_items([request(90, "Other", 3, task_id=17), pr], tasks, epics_named={100: {51}}, epic_of={17: 50})[100][0]
    assert (best.target_id, best.sure) == (17, True)


def test_words_alone_only_suggest_a_task_of_another_epic_than_the_item_names():
    tasks, _ = project_rows()

    def best(named, epic):
        return m.match_items([orca(100, TITLE)], tasks, epics_named={100: named}, epic_of={17: epic})[100][0]
    assert not best({51}, 50).sure and "it names another epic" in best({51}, 50).reasons
    assert not best({"DEMO-E99"}, 50).sure  # one the board does not have is another one too
    assert best({50}, 50).sure and best({50, 51}, 50).sure
    assert best({51}, None).sure  # the task has no epic, so none that differs


def test_closes_in_another_repo_does_not_count():
    tasks = [task(1, "Something"), task(2, "Other")]
    issue = item(7, "Bug report", source="github-issues", ext="acme/other#12", task_id=2)
    assert matches([issue, item(100, "Unrelated words", closes=[12])], tasks) == {}


def test_same_branch_as_a_filed_pr_is_sure():
    tasks = [task(1, "Something"), task(2, "Other")]
    first = item(7, "Part one", task_id=1, branch="perf/erp-loading")
    out = matches([first, item(100, "Part two", branch="perf/erp-loading")], tasks)[100]
    assert (out[0].target_id, out[0].sure) == (1, True)
    assert "same branch as acme/app#7" in out[0].reasons


def test_default_branch_is_no_link():
    tasks = [task(1, "Something"), task(2, "Other")]
    first = item(7, "Part one", task_id=1, branch="main")
    assert matches([first, item(100, "Part two", branch="main")], tasks) == {}


def test_shared_tracker_key_is_sure():
    tasks = [task(1, "fix(OPS-88): retry the reads"), task(2, "Other")]
    out = matches([item(100, "feat(OPS-88): log the root error")], tasks)[100]
    assert (out[0].target_id, out[0].sure) == (1, True)
    assert "both name OPS-88" in out[0].reasons


def test_task_created_long_after_the_item_is_no_match():
    tasks, _ = project_rows()
    tasks[-1]["created_at"] = NOW + 10 * DAY
    pr = item(100, "ERP screens keep header and filters while reloading (loading audit unit C)")
    out = matches([pr], tasks).get(100, [])
    assert all(x.target_id != 17 for x in out)


def test_asks_canceled_and_filed_are_skipped():
    tasks = [task(1, "Checkout page shows the voucher field", question="Which voucher?"),
             task(2, "Checkout page shows the voucher field", status="canceled"),
             *[task(10 + i, s) for i, s in enumerate(FILLER)]]
    title = "Checkout page shows the voucher field"
    rows = [item(100, title), item(101, title, source="hermes-asks"), item(102, title, cat="canceled"),
            item(103, title, task_id=12), item(104, title, project=None)]
    assert matches(rows, tasks) == {}


def test_linked_titles_count_as_the_tasks_text():
    tasks = [task(1, "ERP screens loading audit"), *[task(10 + i, s) for i, s in enumerate(FILLER)]]
    pr = item(100, "ERP screens keep header and filters while reloading, part 2")
    without = {x.target_id: x.score for x in matches([pr], tasks).get(100, [])}
    linked = item(7, "ERP screens keep header and filters while reloading", task_id=1)
    out = {x.target_id: x.score for x in matches([linked, pr], tasks)[100]}
    assert out[1] > without.get(1, 0)


def test_summary_must_share_a_word():
    # Linked titles alone never make a match: the task's own summary must share a word.
    tasks = [task(1, "Loading audit unit C"), *[task(10 + i, s) for i, s in enumerate(FILLER)]]
    linked = item(7, "ERP screens keep header and filters while reloading", task_id=1)
    assert matches([linked, item(100, "ERP screens keep header and filters while reloading")], tasks) == {}


# --- task -> epic ---

def test_erp_task_files_to_the_erp_epic():
    tasks, epics = project_rows()
    out = m.match_tasks(tasks, epics, [])[17]
    assert (out[0].target_id, out[0].sure) == (50, True)
    assert any("'erp' is in the epic title" in r for r in out[0].reasons)


def test_epic_needs_title_word_and_neighbours():
    tasks, epics = project_rows()
    tasks[-1]["summary"] = "Demo screens keep header and filters while loading"  # no ERP word
    assert all(not x.sure for x in m.match_tasks(tasks, epics, []).get(17, []))


def test_word_in_two_epic_titles_is_not_sure():
    tasks, epics = project_rows()
    epics.append(epic(52, "ERP reports"))
    tasks += [task(30 + i, f"ERP report {s}", epic=52) for i, s in enumerate(("sales", "stock", "rent"))]
    out = m.match_tasks(tasks, epics, []).get(17, [])
    assert not any(x.sure for x in out)


def test_done_and_canceled_epics_are_no_target():
    tasks, epics = project_rows()
    epics[0]["board_column"] = "done"
    assert m.match_tasks(tasks, epics, []).get(17) is None


def test_only_open_epicless_non_ask_tasks_are_subjects():
    tasks, epics = project_rows()
    t = tasks[-1]
    for change in ({"question": "Which?"}, {"status": "done"}, {"epic_id": 50}):
        rows = [*tasks[:-1], {**t, **change}]
        assert 17 not in m.match_tasks(rows, epics, []), change
    # a task whose only live link is done is done too
    links = [item(7, "x", task_id=17, cat="done")]
    assert 17 not in m.match_tasks(tasks, epics, links)
    links = [item(7, "x", task_id=17, cat="done"), item(8, "y", task_id=17, cat="in_progress")]
    assert 17 in m.match_tasks(tasks, epics, links)


def test_never_epic_of_another_project():
    tasks, epics = project_rows()
    for e in epics:
        e["project_id"] = 2
    assert m.match_tasks(tasks, epics, []).get(17) is None


def test_idents_and_conflict():
    a = m.idents("Meta ad angle A pusaran v2 (C17, OPS-88) #12")
    assert a["label:angle"] == {"a"} and a["label:v"] == {"2"} and a["code:C"] == {"C17"}
    assert a["key:OPS"] == {"OPS-88"} and a["#"] == {"12"}
    assert m.conflict(a, m.idents("angle B")) == "angle"
    assert m.conflict(a, m.idents("angle a, plan 3")) is None
    assert m.conflict(m.idents("fix(OPS-88)"), m.idents("fix(OPS-89)")) == "OPS"
