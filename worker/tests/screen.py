"""What reads say about a record's kind since issue #83. `as_before(answer)` is the same answer without it, for tests that
compare a whole answer written before: they still prove that nothing else changed."""

SAYS = {"kind", "agent", "acts"}


def as_before(v):
    if isinstance(v, list):
        return [as_before(x) for x in v]
    if not isinstance(v, dict):
        return v
    out = {k: as_before(x) for k, x in v.items()}
    if "source" in out and "external_id" in out:  # a link, or the item of an activity row
        out = {k: x for k, x in out.items() if k not in SAYS}
    if "kind" in out and "count" in out and "state" in out:  # one source in `links_summary`
        out = {k: x for k, x in out.items() if k not in {*SAYS, "source", "queue"}}
    out.pop("in_words", None)  # an ask that is answered on the board (loopboard#130)
    if set(out) == {"source", "ref", "url", "page"}:  # `answer_at`
        del out["page"]
    if "reply_code" in out and "link_how" in out:  # a decision view: why it is linked came later (loopboard#108)
        out.pop("link", None)
    if out.get("tracked_only") and "source_url" in out:
        out.pop("source", None)
    return out
