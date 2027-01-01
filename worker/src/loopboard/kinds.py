"""What kind of record an item is (docs/contract.md, Kinds). Every rule of the board asks this file, never a source's name.

A record that came through the gateway says its own kind (`items.record_kind`). Today's connectors do not send one, so
TODAY, the only place in the Worker that names a source, gives each of them its kind and what else a rule may ask about
it. docs/rules-by-kind.md lists every rule that uses it. A test (tests/test_no_source_names.py) refuses a name elsewhere.
"""
import re
from dataclasses import dataclass, field

KINDS = ("work", "run", "change", "request", "question", "follow_up", "context")
WORKING = ("work", "run")
# The commands a source may accept (docs/contract.md, Commands), and those of a source that only takes messages.
ALL_COMMANDS = frozenset(("note", "answer", "send_back", "revise", "cancel", "merge", "close", "validate"))
MESSAGES = frozenset(("note", "answer"))


@dataclass(frozen=True)
class Source:
    """What the rules may ask about a source besides the kind of its records. The defaults are those of a source nobody
    names here: one on the gateway."""
    kind: str = "work"
    # Its records show whether an agent works (a sign of life). False: never sent, so they say nothing about it.
    shows_life: bool = True
    # Its records of work are done by agents.
    agents: bool = True
    # The commands it accepts, and the queue (`runner_messages.runner`) they wait in. The board has no queue for a source
    # on the gateway yet, so such a source accepts none.
    takes: frozenset = frozenset()
    queue: str | None = None
    # An open record of it that waits on the owner asks him, even with no question on it.
    asks_when_his: bool = True
    # The owner decides about its records as cards: what a blocked one does next, whether one in review may go on.
    decided_as_card: bool = False
    # Its question cards travel on the record they are about, and its answers are looked up there (cards.py).
    cards_on_record: bool = False
    # A record of it links the one request it was made for, and shares that request's task (issue_links.py). The claims of
    # its records count in the project it is sent with, and it brings the owner's answers and the codes asked in its chats.
    one_request: bool = False
    # An open record of it is where the answer of a question on its task is posted (decisions.default_target).
    posted_to: bool = False
    # The ids of its records are the keys people name them by, such as `OPS-1`.
    ids_are_keys: bool = False
    # The filing rule may look for the task of a question of it by its text (autofile_match.py).
    filed_by_text: bool = False
    # How a decision found through a record of it says so (`decisions.link_how`).
    link_how: str = "tracker_key"
    # Words, which a source keeps when it moves to the gateway (`words`): its name, one record of it, the source as a place, a
    # wait nobody described, the name people know its site by, and an answer that arrived there.
    name: str | None = None
    item: str | None = None
    place: str | None = None
    wait: str = "a scheduled check"
    site: str | None = None
    answered: str | None = None
    # People write its work as a number ("Item 12"), the last part of its id.
    numbered: bool = False


TODAY = {
    "github": Source("change", takes=ALL_COMMANDS, posted_to=True, link_how="pr", site="GitHub"),
    "github-issues": Source("request", link_how="pr", site="GitHub"),
    "kanban": Source("work", takes=ALL_COMMANDS, queue="hermes", asks_when_his=False, decided_as_card=True, posted_to=True,
                     link_how="card_id", item="Kanban card", place="Kanban", wait="scheduled"),
    "orca": Source("work", takes=ALL_COMMANDS, queue="orca", asks_when_his=False, one_request=True, item="Orca item",
                   place="Orca", numbered=True),
    "paperclip": Source("work", shows_life=False, takes=MESSAGES, queue="paperclip", cards_on_record=True, ids_are_keys=True, name="Paperclip",
                        answered="Answered on its card in Paperclip"),
    "hermes-asks": Source("question", takes=ALL_COMMANDS, queue="hermes", site="Hermes"),
    "asks": Source("question", filed_by_text=True),
    "hermes-threads": Source("follow_up", site="Hermes"),
    "wiki": Source("context"),  # sends notes only, no records
}
GATEWAY = Source()
# A name nobody knows that posts to /api/ingest: plain work, about which the rules know nothing more.
OTHER = Source(shows_life=False, agents=False, asks_when_his=False)
# Words a task's owner may hold that name a connector or a script, not who does the work.
NOT_A_PERSON = frozenset(TODAY) - {"hermes-threads", "wiki"} | {"planned", "migration"}

# The queues of commands. An agent host pulls RUNNERS itself; CARRIED has a delivery script of ours, which says why a
# message waits or was not sent. FALLBACK takes a command about work that no queue owns, such as a pull request alone.
RUNNERS = ("hermes", "orca")
CARRIED = "paperclip"
FALLBACK = "hermes"
ASK_TARGET = "hermes-ask:"
ANSWERS = "hermes-asks"  # the source whose questions are answered on the board, through the FALLBACK queue
# Where today's asks connector says a question was asked: its words, and the contract's (`asked_in.kind`).
PLACES = {"orca_chat": "chat", "orca_worker": "run", "telegram": "topic", "job": "job"}
CHAT, RUN, TOPIC = "orca_chat", "orca_worker", "telegram"
ON_BOARD, IN_CHAT = "loopboard", "telegram"  # `decisions.answered_via`
# A target (`<word>:<id>`) names a record by its source; this word stands for both sources of its site.
_SITES = {"github": ("github", "github-issues")}


ONE_KIND = {n: s.kind for n, s in TODAY.items() if not s.one_request}


def source(name: str) -> Source:
    """One of the sources that post to /api/ingest."""
    return TODAY.get(name, OTHER)


def of(i: dict) -> Source:
    """What the source of a record can do. One that came through the gateway gets nothing from its name, so a source
    that moves there keeps no rule of its old connector."""
    return GATEWAY if i.get("record_kind") else source(i.get("source"))


def words(i: dict) -> Source:
    """The words for the source of a record. They go by its name, so a source reads the same before and after it moved to
    the gateway. For texts only: what a rule asks is in `of`."""
    return source(i.get("source"))


def kind(i: dict) -> str:
    """The kind of a stored item, or of any row with its `source`, `external_id` and `record_kind`."""
    if own := i.get("record_kind"):
        return own
    name = i.get("source")
    if name in ONE_KIND:  # asked tens of thousands of times for one board
        return ONE_KIND[name]
    # One agent's session of an item (`<item>/<session>`).
    s = source(name)
    return "run" if s.one_request and "/" in str(i.get("external_id")) else s.kind


def is_(i: dict, *kinds: str) -> bool:
    return kind(i) in kinds


def approval(i: dict) -> bool:
    """An approval that today's connector sends as work, though it asks something. The gateway sends it as a question."""
    return of(i).cards_on_record and str(i.get("external_id")).startswith("approval:")


def agent_work(i: dict) -> bool:
    """Work an agent does, whether or not the board can see it working."""
    return kind(i) in WORKING and of(i).agents and not approval(i)


def seen_working(i: dict) -> bool:
    """Work whose source shows whether its agent works."""
    return kind(i) in WORKING and _shows_life(i)


def queue(i: dict) -> str | None:
    """The queue that carries every command to the agent of this record, or None."""
    s = of(i)
    return s.queue if "send_back" in s.takes else None


def tracked(i: dict) -> bool:
    """Work the board only follows: its source takes no command, or nothing but messages."""
    return kind(i) in WORKING and of(i).agents and queue(i) is None


def tracked_by_key(i: dict) -> bool:
    """An issue people name by its key (`OPS-1`), whichever way it came in."""
    return words(i).ids_are_keys and kind(i) == "work" and not str(i.get("external_id")).startswith("approval:")


def takes_notes(i: dict) -> bool:
    return tracked(i) and not approval(i) and "note" in of(i).takes and of(i).queue is not None


def reviewed_here(i: dict) -> bool:
    """A change the owner may have merged, sent back or closed from the board."""
    return kind(i) == "change" and "merge" in of(i).takes


def filed_by_text(i: dict) -> bool:
    """Whether the filing rule may read it: not a question, unless its source leaves that to the rule."""
    return kind(i) not in ("question", "context") or not i.get("record_kind") and of(i).filed_by_text


def _shows_life(i: dict) -> bool:
    """Whether the source of a record shows if its agent works. A source on the gateway does once it has sent a sign of life
    (`life`, read with the records): until then the board can't say `Running` or `Not running` of its work."""
    return of(i).shows_life and i.get("life") != 0


def for_screen(i: dict) -> dict:
    """What the screens ask about a record: its `kind`; `agent`, when it shows whether an agent works; `acts`, when the
    task page asks what may be sent about it; `gateway`, when it came that way."""
    k, s = kind(i), of(i)
    out = {"kind": k}
    if k in WORKING and _shows_life(i):
        out["agent"] = True
    if k in WORKING and s.agents or s.takes or i.get("record_kind") and k in ("question", "change"):
        out["acts"] = True
    if i.get("record_kind"):
        out["gateway"] = True
    return out


def summary_key(i: dict) -> str:
    """The records counted together on a card: a source of today by its name, one on the gateway by its kind as well.
    An agent's run counts with the work, as today's do."""
    return f"{i['source']} {'work' if i['record_kind'] == 'run' else i['record_kind']}" if i.get("record_kind") else i["source"]


def queue_target(i: dict) -> str | None:
    """The queue's own name for the record it acts on; None when no queue owns it."""
    if queue(i) is None:
        return None
    if kind(i) == "question":
        return ASK_TARGET + i["external_id"]
    return f"{i['source']}:{str(i['external_id']).split('/', 1)[0] if of(i).one_request else i['external_id']}"


def number(i: dict) -> str:
    """`#7` for a record its source numbers (`owner/repo#7`), else its id."""
    repo, hash_, n = str(i.get("external_id") or "").rpartition("#")
    return f"#{n}" if hash_ or not repo and n.isdigit() else n


def noun(i: dict) -> str:
    """What one record of the source is called: `Desk item`, `Desk request`."""
    if known := words(i).item:
        return known
    if not i.get("record_kind") or i["source"] in TODAY:
        return f"{i['source']} item"
    return f"{called(i['source'])} {'item' if i['record_kind'] == 'work' else i['record_kind'].replace('_', '-')}"


def place(name: str) -> str:
    return source(name).place or name


def named(name: str) -> str:
    return source(name).name or place(name)


def called(name: str) -> str:
    """The name of a source on the gateway, in a sentence: `Desk`, `Paperclip`, `GitHub`."""
    if mine := source(name).name or source(name).place or source(name).site:
        return mine
    s = name.replace("-", " ").replace("_", " ")
    return f"{s[:1].upper()}{s[1:]}"


def only_a_source(owner: str, items=()) -> bool:
    """An owner that names a connector or a script, so nobody is named yet."""
    return owner in NOT_A_PERSON or any(i.get("record_kind") and i["source"] == owner for i in items)


def target_refs(target) -> list[str]:
    """The stored items (`<source>:<external_id>`) a decision's target may name. [] for `thread` or no target."""
    if not isinstance(target, str) or ":" not in target:
        return []
    word, ref = target.split(":", 1)
    return [f"{s}:{ref}" for s in _SITES.get(word, (word,))]


def target_pull(target) -> tuple[str, str] | None:
    """The repo's own name and the number a `github:<owner/repo#n>` target names, else None."""
    word, _, ref = (target or "").partition(":")
    repo, _, n = ref.rpartition("#")
    return (repo.rsplit("/", 1)[-1], n) if word == "github" else None


_REQUEST = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/([0-9]+)/?")


def request_of(address: str) -> str | None:
    """The id a request of today's source has on the board, from the page a gateway record links; None for any other address."""
    m = _REQUEST.fullmatch(address)
    return f"{m[1]}#{m[2]}" if m else None


def sql_place(a: str) -> str:
    """Where a question was asked, as a contract address. One that came the old way holds the bare id (`PLACES`)."""
    return (f"case when {a}.answer_url is not null then {a}.asked_ref "
            + " ".join(f"when {a}.asked_kind = '{mine}' then '{theirs}:' || {a}.asked_ref" for mine, theirs in PLACES.items()) + " end")


def bare_place(address: str) -> str:
    """The address of a place without its word, as today's questions hold it."""
    word, _, ref = address.partition(":")
    return ref if word in PLACES.values() else address


_CHANGE = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/([0-9]+)/?")


def change_at(address: str | None) -> str | None:
    """What the board calls the change at this page (`github:acme/app#7`), else the address itself."""
    m = address and _CHANGE.fullmatch(address)
    return f"{_names('change')[0]}:{m[1]}#{m[2]}" if m else address


def stored_place(word: str) -> str:
    return next(mine for mine, theirs in PLACES.items() if theirs == word)


def stored_via(word: str | None) -> str | None:
    """`answered_via` as it is stored: null for an answer given at the source."""
    return {"board": ON_BOARD, "chat": IN_CHAT}.get(word)


def refs_by_key(keys) -> list[str]:
    return [f"{n}:{k}" for n, s in TODAY.items() if s.ids_are_keys for k in keys]


# What a question's context opens with: `Item 12` or `item #12` (one item, not a list), or `acme/app#7`, `app#7`, `desk#7`.
_OPENS_ITEM = re.compile(r"\s*(?:[A-Z][a-z]+ )?items?\s*#?(\d{1,6})\b(?!\s*(?:[,&/-]|and\b|to\b)\s*#?\d)", re.I)
_OPENS_REF = re.compile(r"\s*((?:[\w.-]+/)?[\w.-]+#\d{1,7})\b")
_ANY_ITEM = re.compile(r"\bitems?\s*#?(\d{1,6})\b", re.I)
_ANY_REF = re.compile(r"(?<![\w./-])((?:[\w.-]+/)?[A-Za-z][\w.-]*#\d{1,7})\b")


def opens_with(text: str | None) -> str | None:
    """The one item or request a text starts with, as the end of its id (`#12`, `app#7`). A name further on is often of other
    work ("as in item 12"), so it is no more than a hint (`mentions`)."""
    if m := _OPENS_ITEM.match(text or ""):
        return "#" + m[1]
    m = _OPENS_REF.match(text or "")
    return m[1] if m else None


def sole_ref(text: str | None) -> str | None:
    """The one pull request or issue a question names with its repo (`app#7`, `acme/app#7`); None when it names several. The
    question itself is about it, unlike its context."""
    found = list(dict.fromkeys(_ANY_REF.findall(text or "")))
    return found[0] if len({(f.rpartition("/")[2]).lower() for f in found}) == 1 else None


def mentions(text: str | None) -> list[str]:
    text = text or ""
    return list(dict.fromkeys([*("#" + n for n in _ANY_ITEM.findall(text)), *_ANY_REF.findall(text)]))


def named_by(ref: str, i: dict) -> bool:
    """Whether `ref` (from `opens_with` or `mentions`) names this record. A bare number is one item, never a request."""
    ext = str(i["external_id"])
    item = words(i).numbered and "/" not in ext
    if ref.startswith("#"):
        return item and f"#{ext}".endswith(ref)
    return ext == ref and (item or is_(i, "change", "request")) or is_(i, "change", "request") and ext.endswith("/" + ref)


def sql_named_by(a: str, ref: str) -> str:
    """`named_by` as SQL, for a column or value `ref`."""
    items = _list(n for n, s in TODAY.items() if s.numbered)
    return (f"(({a}.source in ({items}) and instr({a}.external_id, '/') = 0 or {sql_is(a, 'change', 'request')}) "
            f"and '#' || {a}.external_id like '%' || {ref} and ({a}.external_id = {ref} or substr({ref}, 1, 1) = '#' and {a}.source in ({items}) "
            f"or {a}.external_id like '%/' || {ref}))")


def page(target) -> str | None:
    """The public page of a target whose item is not on the board."""
    word, _, ref = target.partition(":")
    repo, hash_, n = ref.rpartition("#")
    return f"https://github.com/{repo}/issues/{n}" if word in _SITES and hash_ else None


# --- the same in SQL ---

def _names(*kinds: str) -> list[str]:
    return [n for n, s in TODAY.items() if s.kind in kinds]


def _list(words) -> str:
    return ", ".join(f"'{w}'" for w in words)


def sql_today(a: str, *kinds: str) -> str:
    """Today's records of these kinds. A constant list of names, so a partial index on the source still serves it."""
    names = _names(*kinds)
    return f"{a}.source = '{names[0]}'" if len(names) == 1 else f"{a}.source in ({_list(names)})"


def sql_own(a: str, *kinds: str) -> str:
    """The records of these kinds that say so themselves."""
    return f"{a}.record_kind = '{kinds[0]}'" if len(kinds) == 1 else f"{a}.record_kind in ({_list(kinds)})"


def sql_is(a: str, *kinds: str) -> str:
    """Whether the item `a` is of one of these kinds (`run` is asked together with `work`)."""
    return f"({sql_own(a, *kinds)} or {a}.record_kind is null and {sql_today(a, *kinds)})"


def sql_halves(select: str, a: str, *kinds: str) -> str:
    """`select ... from items <a> ...` over all records of these kinds: each half uses its own index, `sql_is` uses none."""
    return (f"{select} where {sql_today(a, *kinds)} and {a}.record_kind is null "
            f"union {select} where {a}.record_kind in ({_list(kinds)})")


def sql_filed_by_text(a: str) -> str:
    asked = [n for n in _names("question", "context") if not TODAY[n].filed_by_text]
    return f"(coalesce({a}.record_kind, '') not in ('question', 'context') and ({a}.record_kind is not null or {a}.source not in ({_list(asked)})))"


def sql_not(a: str, *kinds: str) -> str:
    return f"(coalesce({a}.record_kind, '') not in ({_list(kinds)}) and ({a}.record_kind is not null or not {sql_today(a, *kinds)}))"
