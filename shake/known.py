"""Behaviour that looks like a fault and is right. One list, each with its reason. An entry says which findings it explains:
`(finding, steps, facts) -> bool`, where `facts` has the times at which each record reached the board (`arrived`),
the records auto-filing placed (`auto`), the issues an item links (`issues`) and the closed tasks (`closed`)."""

WAIT = 45 * 60
# Where a record is filed, and what its task then says. A title, a status or a text of a record never depends on the order.
FILED = ("order.tasks", *(f"order.item.{k}" for k in ("task", "epic", "project", "filing", "named_key")))


def _late_issue(f, steps, facts):
    """About an Orca item with an issue that reached the board more than 45 minutes after it."""
    if f["check"] not in ("pair.split", *(c.replace("order.", "state.") for c in FILED)) and not f["check"].startswith("state.task."):
        return False
    return any(item in f["where"] or issue in f["where"] or issue.replace("github-issues", "its issue") in f["where"]
               for item, issues in facts["issues"].items() for issue in issues
               if facts["arrived"].get(issue, 0) - facts["arrived"].get(item, 0) >= WAIT)


KNOWN = [
    ("first come", lambda f, s, x: f["check"] in FILED or f["check"].startswith("order.task."),
     "A record that has a task keeps it (docs/connectors.md, 'An existing filing always wins'), and an issue that several items link belongs to "
     "none of them. So which source was read first decides, with nothing going wrong at all."),
    ("late issue", _late_issue,
     "An Orca item waits at most 45 minutes for the issue it links (docs/api.md, 'claims'), then it gets a task of its own and keeps it."),
    ("its issue decides", lambda f, s, x: f["check"] == "filing.not_by_key" and len(x["issues"].get(f["where"], ())) == 1,
     "An Orca item that links one issue is on the issue's task, in the project and epic of the issue, whatever epic its own title names "
     "(docs/connectors.md, 'Its GitHub issue')."),
    ("alike titles", lambda f, s, x: f["check"].startswith("filing.wrong_") and f["where"] in x["auto"],
     "Auto-filing puts an unfiled record on the task whose title has the same words (docs/design-auto-filing.md). Its history says so and why."),
    ("closed task", lambda f, s, x: f["check"].endswith("task.waiting_on") and x["closed"].get(f["where"]),
     "Nobody waits on a task that is done or canceled, so the waiter it was closed with has no meaning."),
]


def split(found: list[dict], steps: list[dict], facts: dict) -> tuple[list[dict], dict[str, int]]:
    """(the faults, how many findings each known entry explains)."""
    faults, why = [], {}
    for f in found:
        name = next((n for n, hit, _ in KNOWN if hit(f, steps, facts)), None)
        if name is None:
            faults.append(f)
        else:
            why[name] = why.get(name, 0) + 1
    return faults, why
