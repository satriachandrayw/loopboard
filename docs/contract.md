# Connector contract, version 1

What a connector and Loopboard's gateway say to each other, as JSON over HTTPS.

A **connector** is a small program for one source of work: a tracker, a code host, an agent tool. It reads its source
and tells the **gateway** what is there. The gateway stores every message and passes it to the **board**, the pages a
person looks at. The board sorts records into projects, epics and tasks: a task is one piece of work, and several
records can belong to it. The person whose board it is, is the **owner**. The gateway also keeps the owner's notes and
answers until the connector collects them.

The contract names no product. You can write a connector for any source, in any language, from this page alone. The
gateway knows which source is speaking from the key, never from the message.

- [contract.schema.json](contract.schema.json) is the same format for a program to check. The field tables below are made
  from it.
- [The test kit](../contract-kit/README.md) says whether your connector, or a gateway, follows this page.
- [Where today's fields go](contract-fields.md) is for the connectors written before this page.

> **What is live today:** only `run.report`. Until the gateway is built, send it [alone](#a-report-alone) to the board's
> own path `/api/ingest/messages`, and records to [`POST /api/ingest`](api.md#post-apiingest). Everything else on this
> page, the paths included, is what the gateway will take. You can already write a connector for it and test it with the
> kit.

## In short

1. The connector always starts the call. The gateway never calls you.
2. Tell the gateway about a record when it is new or has changed, with its full current state.
3. At least once an hour, send a list of everything that is open. The gateway answers with what it misses, and closes
   what is no longer there.
4. Collect the owner's commands, carry each one out once, and say what became of it.
5. End every run with a report: good, partly good or failed.

## A first connector

This is a whole connector that keeps nothing between runs. A made-up library desk is its source. Run it every 15 minutes.

1. Note the time. This is `started_at`.
2. Read every open request at the desk. Turn each into a [record](#record) and work out its fingerprint. If one cannot be
   read, note its id and the reason, and go on.
3. Send a [listing](#listing) with the ids and fingerprints, before any record. Name the ids you could not read in
   `unread`. It is `complete` only if step 2 saw every record.
4. The answer names the records to send. Send each one as `record.changed`.
5. Send the [report](#runreport).

It costs one listing per run. A connector that remembers which fingerprint the gateway accepted for each record can send
the changed ones at once, and a listing only every hour. If it loses that memory, the next listing repairs it.

A request that is finished is no longer open, so this connector would leave it out and the gateway would close it
without knowing how it ended. To say how it ended, also name recently finished requests in the listing, for example
those of the last two days. The gateway then asks for their last state like any other.

## Address, key and requests

You get two things for a new source: an **address**, such as `https://gateway.example`, and a **key**. All paths on this
page come after the address.

| Request | What it does |
| --- | --- |
| `POST /messages` | send messages |
| `POST /commands/take` | collect commands |
| `POST /commands/<id>/report` | say what became of a command |
| `GET /commands/delivered` | list the delivered commands that still wait for a reply |

- Send `Authorization: Bearer <key>` with every request, and `Content-Type: application/json` with a body.
- Send a `User-Agent` that names your connector. Some hosts refuse the default one of a programming library.
- Use HTTPS. Plain HTTP is only for `localhost` in a test. Do not follow redirects, so the key never goes elsewhere.
- Allow 30 seconds for an answer.

**Keys.** Each connector has its own key. With it you can write only your own source's records and collect only its
commands. Two sources may use the same record ids and message ids without harm. Two keys of one connector may work at
the same time, so that a new one can be tried before the old one is switched off. The gateway stores only a fingerprint
of the key.

**Adding a source.** You state once what the connector can do. This is not a message: whoever runs the gateway enters it
when the key is made.

```json declaration
{"contract": 1, "name": "Library desk", "every_minutes": 15, "commands": ["note", "answer"], "can_look_up": true}
```

<!-- table: declaration -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `contract` | yes | `1` | the version of this format |
| `name` | yes | text, 1 to 60 characters | the name the board shows |
| `every_minutes` | yes | whole number, 1 to 10,080 | how often it reads the source |
| `commands` | yes | list, each text, 1 to 40 characters | the kinds of command it accepts. `[]` for none |
| `can_look_up` |  | `true` or `false` | `true`: it can find out at the destination whether a command was already carried out. Needed when it accepts any |
<!-- end -->

## Messages

Send 1 to 100 messages in one request, in the order they happened. One request holds at most 1,000,000 bytes.

```json request
{"messages": [
  {"contract": 1, "id": "5f0c1d6e2b7a4c39", "type": "record.changed", "record": {
    "id": "142", "version": 1798222231, "fingerprint": "9c1185a5c5e9fc54", "kind": "work",
    "title": "Fix the export button", "state": "in_progress", "waits_on": "agent:helper",
    "addresses": ["https://tracker.example/142"],
    "links": [{"type": "delivered_by", "to": "https://code.example/pull/7"}]}},
  {"contract": 1, "id": "a41b0c77d2e94f10", "type": "record.gone", "record": {"id": "139", "version": 1798222240}}
]}
```

<!-- table: envelope -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `contract` | yes | `1` | the version of this format |
| `id` | yes | text, 1 to 64 characters | this message's own id. The same one when the same message is sent again, a new one for everything else |
| `type` | yes | `record.changed`, `record.gone`, `listing`, `run.report` | what the message says |
<!-- end -->

| `type` | Carries | Says |
| --- | --- | --- |
| `record.changed` | `record` | this record is new or changed; here is its full current state |
| `record.gone` | `record` | the source no longer has this record |
| `listing` | `listing` | everything that is open right now, as ids and fingerprints |
| `run.report` | `run` | how the run went |

### The answer

```json answer
{"results": [
  {"id": "5f0c1d6e2b7a4c39", "status": "accepted"},
  {"id": "a41b0c77d2e94f10", "status": "older", "version": 1798222300}
]}
```

There is one result per message, in the same order. A bad message never stops the ones beside it.

| `status` | Meaning | What you do |
| --- | --- | --- |
| `accepted` | the gateway has stored it | nothing |
| `older` | the gateway already has something newer, so this changed nothing | nothing for a record, the next listing settles it, and nothing for a report. For a listing see below |
| `set_aside` | the message cannot be used. It is kept with its `reason` for a person to see | name the record in `skipped` of the run's report. Do not send it again in this run |

<!-- table: result -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` |  | text | the message's id. Missing when it could not be read |
| `status` | yes | `accepted`, `older`, `set_aside` | what became of the message; see the table above |
| `repeat` |  | `true` or `false` | `true`: this message was already here. The rest is the answer it got the first time |
| `reason` |  | text | with `set_aside`: what is wrong, naming the field |
| `version` |  | whole number | with `older`, about a record: the version the gateway holds |
| `ignored` |  | list, each text | fields the gateway does not know, such as `record.colour` |
| `send` |  | list, each [asked](#the-answer-to-a-listing) | answer to a `listing`: records to send now |
| `closed` |  | whole number, 0 or more | answer to a `listing`: how many records it closed |
| `held` |  | whole number, 0 or more | answer to a `listing`: how many it would have closed, but was held back |
<!-- end -->

- `accepted` means stored, not yet shown. The gateway passes it to the board right after.
- Treat a status you do not know as `set_aside`, and a field you do not know as if it were not there.
- `ignored` helps you find a typing mistake: the rest of the message was used.
- When the record is later sent in a form that can be used, the person no longer sees the old message.
- A listing that is not `accepted` makes the run `failed`, with a reason: nothing was compared. For `older`, either
  another run overtook this one or your clock went back.

### Sending again

A message counts as sent only when you have its result. If there is no answer, you cannot know whether it arrived.

- **In the same run,** send the same request again with the **same ids**. Try three times at most, and wait longer each
  time, for example 2 and then 4 seconds. The gateway knows the ids it has: it does nothing twice, and gives the answer
  it gave the first time, with `"repeat": true`.
- **In a later run,** do not keep the old messages. Read the source again and send what is there now, with new ids.
- **Never use an id for anything else.** The gateway looks only at the id, so a new message under a used id is lost.
  Take a random id of at least 16 hex characters, never a counter or a code worked out from the content. A record that
  changes and then changes back would get a used id.

The gateway remembers ids for 30 days.

### When the whole request fails

Then nothing in it was stored. The body is `{"error": "<word>", "detail": "<sentence>"}`. Decide by the status code.

| Status | Meaning | What you do |
| --- | --- | --- |
| 401 | unknown key | stop the run |
| 403 | this key may not do this, or the source is switched off | stop the run |
| 404 | no such path, or no such command of yours | leave it |
| 409 | your hold on this command is over. Only for `waiting`, `unsure` and `not_sent` | leave the command alone |
| 413 | more than 1,000,000 bytes | send smaller requests. A record that is too large alone is skipped and reported. For a listing see [below](#listing) |
| 422 | not JSON, no `messages` list, or more than 100 | a fault in the connector. The run failed |
| 429 | too many requests | wait as many seconds as `Retry-After` says, or a minute, then send again with the same ids |
| any other from 300 to 499 | the address is wrong, or a fault in the connector | stop the run |
| 500 and up, or no answer | the gateway has a problem | [send again](#sending-again) |

An answer that is not JSON, or has another number of results than you sent messages, counts as no answer.

## Record

A record is one thing at the source. Always send its **full current state**: a field you leave out is cleared, unless
you name it in `not_read`.

<!-- table: record -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text, 1 to 200 characters | the source's own id for it. It never changes and is never used for something else |
| `version` | yes | whole number | rises when the record changes; see [Versions](#versions-and-ties) |
| `fingerprint` | yes | text, 1 to 64 characters | short code worked out from the content; see [Fingerprints](#fingerprints) |
| `kind` | yes | `work`, `run`, `change`, `request`, `question`, `follow_up`, `context` | what it is; see [Kinds](#kinds) |
| `title` | yes | text, 1 to 300 characters | one line |
| `state` |  | `backlog`, `todo`, `in_progress`, `blocked`, `review`, `done`, `canceled` | where it stands. The first five are open. Needed for every kind but `context` |
| `waits_on` |  | who | who has the next step. Needed while the record is open; see [Who it waits on](#who-it-waits-on) |
| `url` |  | text, at most 500 characters, must match `^https?://\S+$` | page a person opens. Without it, the first web address in `addresses` |
| `shown_as` |  | text, 1 to 200 characters | the id people know it by, when that is not `id`, such as `helper#142`. It may change; `id` never does |
| `addresses` |  | list, at most 20, each address | names this record answers to, so others can link to it; see [Links](#links-by-address) |
| `links` |  | list, at most 100, each [link](#links-by-address) | what it has to do with other records |
| `project` |  | text, must match `^[A-Z][A-Z0-9]{1,9}$` | the board's project key. Needed for kind `context` |
| `epic` |  | text, must match `^[A-Z][A-Z0-9]{1,9}-E[0-9]+$` | key of the epic it belongs to |
| `task` |  | text, must match `^[A-Z][A-Z0-9]{1,9}-[0-9]+$` | key of the task it belongs to |
| `refs` |  | list, at most 10, each text, must match `^[A-Z][A-Z0-9]{1,9}-[0-9]+$` | other names people use for it in titles, such as `OPS-1` |
| `own_task` |  | `true` or `false` | `true`: make a task for it when it belongs to none. Default `false` |
| `catch_all` |  | `true` or `false` | `true` on one record of the source: a `follow_up` that is about nothing known goes to this record's task |
| `source_state` |  | text, 1 to 100 characters | the state in the source's own words |
| `owner` |  | who | who is responsible for it, whoever has the next step |
| `blocked_reason` |  | `needs_input`, `other` | why it is `blocked`. `needs_input`: someone has to answer something |
| `next_step` |  | text, 1 to 200 characters | the next step, one line |
| `last_activity_at` |  | time | when work on it last moved. Without it, when the gateway got this version |
| `text` |  | text, 1 to 16,000 characters | the full description, Markdown allowed. A task's goal and description are read from it |
| `done_when` |  | text, 1 to 300 characters | what must be true when it is finished |
| `labels` |  | list, at most 20, each text, 1 to 50 characters | the source's labels |
| `progress` |  | list, at most 10, each [progress](#progress) | newest lines someone wrote on it. The board also keeps the ones it got before |
| `sign_of_life` |  | object: [sign_of_life](#sign_of_life) | last time an agent was seen working on it |
| `wait` |  | object: [wait](#wait) | a planned wait. `{}` means it waits and nothing is booked |
| `answers` |  | list, at most 20, each [given_answer](#given_answer) | answers the owner gave here to questions of any source |
| `asked_here` |  | list, at most 10, each [asked_here](#asked_here) | questions an agent asked here without naming their code; see [asked_here](#asked_here) |
| `change` |  | object: [change](#change) | only for kind `change` |
| `question` |  | object: [question](#question) | needed for kind `question`, and only used there |
| `context` |  | object: [context](#context) | needed for kind `context`, and only used there |
| `not_read` |  | list, at most 20, each `url`, `addresses`, `links`, `project`, `epic`, `task`, `refs`, `source_state`, `owner`, `blocked_reason`, `next_step`, `last_activity_at`, `text`, `done_when`, `labels`, `progress`, `sign_of_life`, `wait`, `answers`, `asked_here`, `change` | names of fields this run could not read. The board keeps what it had for them |
<!-- end -->

- **Leave out a field that has no value.** Do not send `null`: it is a wrong value.
- **A wrong value sets the whole record aside,** also in an optional field. Cut long text yourself, at a word, and end it
  with `…`.
- **A key the board does not have** (`project`, `epic`, `task`) never stops a record. It arrives without that key, for a
  person to place.
- **A part you could not read** goes in `not_read`, by field name, and the field itself is left out. The board then
  keeps what it had. `not_read` is part of what you hash, so the record gets another fingerprint by itself once you can
  read all of it. If the title or the state cannot be read, skip the record instead.
- **Two lists only grow on the board:** lines in `progress` and answers in `answers`. Leaving one out later removes
  nothing. Send the newest ten lines each time. For more than ten new lines since the last run, send the record once per
  ten lines, the oldest lines first and the newest last, all with the same `version`: each message is used in its order,
  so every line arrives. Remember how far you read only once the answers are there, or a failed run loses lines.
- **Pick an id that stays.** If a record can move at the source, from one agent or list to another, leave that name out of
  the id and use the number or code that stays. Under another id it is another record. If people know it by the longer name,
  send that in `shown_as`: the board shows it, and `id` stays what you and the gateway go by.

### Text and times

- Text is counted in characters (Unicode code points), not bytes. The character U+0000 and half of a surrogate pair are not
  text: a message with one of them is set aside.
- A time is written like `2026-12-26T09:30:00Z` or `2026-12-26T16:30:00+07:00`. It always has an offset or `Z`.
- Never send a password or a key. Send a person's private text only when showing it is what the connector is for.

### Kinds

The board's rules ask for the kind of record, never for the source's name.

| `kind` | What it is | Example |
| --- | --- | --- |
| `work` | a piece of work someone or some agent does | a card, an agent's item |
| `run` | one agent working on something, from start to end | one session of an agent |
| `change` | a change that is reviewed and then goes live | a pull request |
| `request` | something people ask for | an issue someone filed |
| `question` | something the owner must answer. It never counts as work | "Send it on Friday?" |
| `follow_up` | a small step an agent owes | "Tell the owner how the check went" |
| `context` | what a project is about, for reading only | a project's page in the notes |

One thing at the source can be two records. An item with a question in it is a `work` record and a `question` record
with a link `about` the item. Give each its own id, such as `142` and `142/question-1`.

### Who it waits on

| Value | Use it when |
| --- | --- |
| `agent:<name>` | an agent has the next step |
| `human:<name>` | **the owner of the board** has the next step. This puts the record in front of the owner, so never use it for anyone else |
| `source:<name>` | anyone or anything else has it: another person, a test run, a time or an event |

In `owner` you may name any person with `human:<name>`. The name of the board's owner is a setting of your connector.

A name has 1 to 64 letters, digits, dots, underscores or hyphens. Write `Jane Doe` as `jane-doe`: a space makes the
value wrong.

### Fingerprints

A fingerprint is a short code for a record's content. The gateway never works it out itself. It only compares the one in
your listing with the one that came with the record.

- The same content gives the same fingerprint in every run. Other content gives another one.
- Work it out from everything you send except `version` and `fingerprint`. A good way: write the record as JSON with
  sorted keys, take the SHA-256 of that text, and use the first 32 characters in hex.
- If you write the connector anew, in another language for example, the codes may all change. Then every record is sent
  once more, and nothing else happens.
- To have every record sent again, for example after you add a field, put a number of your own into what you hash and
  raise it.

### Versions and ties

The version decides which of two messages about a record is newer. An older one never replaces a newer one, in whatever
order they arrive.

- Use the time the record last changed at the source, as a number. If the source has no such time, use the time you read
  it.
- Keep to one unit for good. Going from milliseconds to seconds would make everything you send look old.
- **Same version, other content:** the one that arrives later is used. This is normal when something changes that the
  source does not count as a change. The next listing confirms it.
- **One sender at a time.** Take one run at a time, and wait for each answer before the next request. Then your messages
  cannot overtake each other. If your source also calls the connector live, the live call and the run share a lock that
  is held from reading the source until the answer is there. The same holds for an old and a new copy of the connector
  while you replace it.

### Links by address

A record lists the addresses it answers to. Another record links to it by one of them, so neither connector needs to know
the other.

- An address is a web address, or a word and an id for something that has no page: `desk:142`, `chat:7731`.
- Addresses are compared letter by letter. Send each exactly as the source writes it, and list every form others may use.
- **All sources share the addresses.** That is how a link reaches a record of another source. So an address or a code
  must mean the same thing on the whole board. If your codes could also be another source's, put a word of your own in
  front.
- A code is never used again for another question.
- An address belongs to one record. If a second record claims it, links keep going to the first. An address is free
  again when its record is sent without it. A record that is closed or gone keeps its addresses, so old links still
  work.
- A link may come before the record it points to. It counts from the moment that record arrives.
- A question with a `code` also answers to `code:<code>`. You need not list that address.
- If a chat or a page is only about this record, list its address too. A question asked there then finds this record.

<!-- table: link -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `type` | yes | text, at most 40 characters, must match `^[a-z_]+$` | see the table below |
| `to` | yes | address | an address of the other record |
| `in` |  | address | only with `asks`: the place where the question was seen. The link counts only when the question's `asked_in` is that place |
<!-- end -->

| `type` | From this record to | What the board does |
| --- | --- | --- |
| `delivered_by` | the change that delivers it | puts both on one task, when they are of one project |
| `delivers` | the work this change delivers | puts both on one task, when they are of one project |
| `worked_by` | the run that works on it | puts both on one task |
| `requested_by` | the request it was made for | puts both on one task |
| `closes` | the request it says it will close | a hint for a person or a filing rule, no more |
| `about` | what a question or follow-up is about | puts it on that record's task |
| `asks` | a question that was asked for it | shows the question on this record's task |

A type the board does not know is kept and does nothing.

### The parts of a record

#### progress

<!-- table: progress -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text, 1 to 80 characters | the source's own id for the line, unique within the record. A line already known is not stored again |
| `at` | yes | time | when it was written |
| `by` | yes | text, 1 to 64 characters | who wrote it. The owner's own lines are `human:<name>` |
| `kind` | yes | `comment`, `report`, `result`, `blocked` | what sort of line it is |
| `text` | yes | text, 1 to 300 characters | plain text, one line |
<!-- end -->

#### sign_of_life

Send it while an agent works, and keep sending the last one after it stops. The board says "quiet" when it gets old.

<!-- table: sign_of_life -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `at` | yes | time | when the agent was last seen working |
| `note` |  | text, 1 to 120 characters | what it was doing, one line |
| `idle` |  | `true` or `false` | `true`: the agent ended its turn and waits for input |
<!-- end -->

#### wait

<!-- table: wait -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `until` |  | time | when it wakes by itself |
| `event` |  | text, 1 to 80 characters | what can wake it sooner, one short phrase |
<!-- end -->

#### given_answer

The owner answered a question where the record lives, not on the board. The first answer to a question counts.

<!-- table: given_answer -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `to` | yes | address | address of the question, such as `code:D-12` |
| `text` | yes | text, 1 to 2,000 characters | the answer in the owner's words |
| `at` | yes | time | when it was given |
| `by` | yes | text, at most 80 characters, must match `^human:\S.*$` | `human:<name>` |
| `id` | yes | text, 1 to 80 characters | the source's own id for the answer |
<!-- end -->

#### asked_here

An agent wrote a question on the record and registered the same question elsewhere, with a code, but did not write the code down.
The board looks for that question: asked in the same place, at most two minutes apart, with the same choices. When exactly one
fits, it belongs to this record, and an answer in `answers` to this `address` closes it. Otherwise nothing happens.

<!-- table: asked_here -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `address` | yes | address | an address of its own, such as `ask:142-7`. An answer in `answers` names it in `to` |
| `in` | yes | address | the place where it was asked, as in the `asked_in.address` of the question with the code |
| `at` | yes | time | when it was asked |
| `options` |  | list, at most 10, each text, 1 to 300 characters | the words of its choices |
| `open` |  | `true` or `false` | `true`: the record waits for the answer to it now |
<!-- end -->

#### change

<!-- table: change -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `merged_at` |  | time | when it was merged |
| `live_at` |  | time | when it went live |
| `scope` |  | `docs`, `tests`, `docs_tests`, `code` | what it touches. Anything but `code` has nothing to release |
| `branch` |  | text, 1 to 200 characters | the branch it comes from |
<!-- end -->

#### question

A question's record has `state` `todo` and waits on the owner while `status` is `open`. With any other `status`, send it
with the state `done`, or `canceled` when nobody answered, and without `waits_on`. One with `optional` is sent the same way, `waits_on` too:
the board decides where it stands, and it moves up when you send it without `optional`. Link it `about` its record, or set
`task` or `epic`.

<!-- table: question -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `text` | yes | text, 1 to 300 characters | the question, one line |
| `code` |  | text, 1 to 40 characters, must match `^\S+$` | short code people answer with, such as `D-12`. The question then also answers to the address `code:D-12` |
| `status` | yes | `open`, `answered`, `done`, `failed`, `moot`, `expired`, `dropped` | `answered`: an answer was given. `done` and `failed`: what came of acting on it. `moot`, `expired`, `dropped`: over without an answer |
| `how_to_answer` |  | text, 1 to 200 characters | one line that says where or how to answer |
| `options` |  | list, at most 40, each [choice](#choice) | the choices |
| `pick` |  | text, 1 to 200 characters | id of the choice the asker recommends |
| `details` |  | text, 1 to 1,000 characters | why it is asked and what the choices mean. Markdown allowed |
| `details_from` |  | text, 1 to 200 characters | where the details come from, one line |
| `details_drafted` |  | `true` or `false` | `true`: the details were written afterwards, not by the asker |
| `optional` |  | `true` or `false` | `true`: nothing waits for the answer. The board shows it under Later and does not count it. Left out: the owner is needed |
| `asked_at` |  | time | when it was asked |
| `asked_in` |  | object: [asked_in](#asked_in) | where it was asked |
| `answer` |  | text, 1 to 300 characters | the answer in words |
| `answered_by` |  | text, at most 100 characters, must match `^(human\|agent)(:.+)?$` | `human:<name>`, `agent:<name>`, or just `human` or `agent` |
| `answered_at` |  | time | when it was answered |
| `answered_via` |  | `board`, `chat`, `source` | where the answer was given |
| `closed_at` |  | time | when it was over |
| `outcome` |  | text, 1 to 300 characters | what shows that the answer was acted on, one line |
| `form` |  | object: [form](#form) | how the board may ask it by itself, if you also declared `answer`. Without it the board shows the choices and its `url` |
<!-- end -->

#### choice

<!-- table: choice -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text, 1 to 200 characters | the source's id for the choice, such as `a` |
| `label` | yes | text, 1 to 300 characters | the words on it |
| `note` |  | text, 1 to 500 characters | what it means |
<!-- end -->

#### asked_in

<!-- table: asked_in -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `kind` | yes | `chat`, `run`, `topic`, `job` | what sort of place |
| `name` |  | text, 1 to 120 characters | its name, as a person knows it |
| `address` |  | address | its address. A record that has the same address is where the question belongs |
<!-- end -->

#### form

Send a form only when answering does nothing but record a choice. If an answer gives access, spends money or starts
something, leave the form out: the board then shows the question with its link, and the owner answers at the source.

<!-- table: form -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `version` | yes | text, 1 to 64 characters | code worked out from everything the form asks. It comes back with the answer, so you can tell whether the question has changed |
| `type` | yes | `confirm`, `questions` | `confirm`: accept or reject; the question's `options` must hold the two ids `accept` and `reject`. `questions`: one or more questions |
| `reason` |  | `no`, `optional`, `required` | `confirm`: whether a reject takes a reason |
| `reason_label` |  | text, 1 to 240 characters | `confirm`: the words above the reason |
| `tick` |  | list, at most 40, each [choice](#choice) | `confirm`: things to tick when accepting |
| `min` |  | whole number, 0 or more | `confirm`: how many must be ticked |
| `max` |  | whole number, 0 or more | `confirm`: how many may be ticked |
| `ticked` |  | list, at most 40, each text, 1 to 200 characters | `confirm`: ids that are ticked at first |
| `questions` |  | list, 1 to 8, each [form_question](#form_question) | `questions`: the questions |
| `cut` |  | `true` or `false` | `true`: the text shown is shortened, so the person should open the page first |
<!-- end -->

#### form_question

<!-- table: form_question -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text, 1 to 200 characters | the source's id for the question |
| `prompt` | yes | text, 1 to 1,000 characters | the question |
| `note` |  | text, 1 to 500 characters | help text |
| `required` |  | `true` or `false` | `true`: it must be answered. Default `false` |
| `mode` | yes | `single`, `multi`, `text` | one choice, several choices, or typed text |
| `options` |  | list, at most 40, each [choice](#choice) | the choices |
| `other` |  | `true` or `false` | `true`: the person may type an answer of their own. Default `false` |
<!-- end -->

#### context

<!-- table: context -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `page` |  | note path | the project's page in the owner's notes |
| `summary` |  | text, 1 to 600 characters | what the project is, plain text |
| `topics` |  | list, at most 30, each [topic](#topic) | what is known about it, in order |
<!-- end -->

#### topic

<!-- table: topic -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `name` | yes | text, 1 to 200 characters | the topic |
| `page` |  | note path | its page |
| `line` |  | text, 1 to 300 characters | one line about it |
<!-- end -->

#### How an answer from the board ends

The board asks a question itself when it has a `form` and you declared the command `answer`. Every other question is answered at
its `url`. You get the answer as a command ([form_answer](#form_answer)), with the choice by its id. What you report about it
decides what happens to the question on the board:

| You report | The question |
| --- | --- |
| nothing yet, or `waiting` | stays answered, off the owner's list. He sees that the answer waits, and your `reason` |
| `unsure` | the same. It does not come back by itself, because the answer may have arrived |
| `delivered` or `acted` | is done, with his answer |
| `not_sent` with `already_answered` | is closed. It takes the answer from your record of the question, so send that record too |
| `not_sent` with `question_gone`, `record_done`, `record_canceled` or `record_not_found` | is closed without an answer |
| `not_sent` with `question_changed` | is open again. The choices show once your record brings the question with another `form.version` |
| `not_sent` with any other reason, or nobody collected it within 24 hours | is open again, with the reason and your `evidence` |

- **Compare before you act:** `answer.form_version` must be the version the question has now. If not, report `question_changed`.
- **Keep sending the question as your source has it,** also while an answer is on its way. The board shows it as he answered it
  until your report, and uses your newest record after that. A record that still says `open` never undoes a delivered answer.
- **What came of it:** send the question later with `done` or `failed` and an `outcome`. The board shows it on the answer.
- **To ask again** after a delivered answer, send a new record with an id of its own.

## A record that is gone

<!-- table: gone -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text, 1 to 200 characters | the id it was sent under |
| `version` | yes | whole number | higher than the last version you sent for this record |
<!-- end -->

- Send it only when the source itself says that the record is deleted or no longer yours to see. A record that is merely
  missing from what you read is the listing's business.
- A finished record is not gone. Send it with the state `done` or `canceled`.
- **The version** must be higher than the last one you sent. Use the time of removal, or the last version plus one if
  that is higher. Because it has a version, an older change that arrives late cannot bring the record back.
- **If the record comes back,** send `record.changed`. If its version is lower than that of the removal, the gateway
  answers `older`, and the next listing asks for it with [the version to use](#the-answer-to-a-listing).

The board closes a record that is gone and keeps its history.

## Listing

```json message
{"contract": 1, "id": "77d09b52c1e84aa3", "type": "listing", "listing": {
  "started_at": "2026-12-26T09:30:00Z", "complete": true,
  "records": [{"id": "142", "fingerprint": "9c1185a5c5e9fc54"}, {"id": "150", "fingerprint": "02be6d1f7a3c9e88"}]}}
```

<!-- table: listing -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `started_at` | yes | time | when the connector began to read the source for this listing, by its own clock |
| `complete` | yes | `true` or `false` | `true` only when every open record the source has is named here, in `records` or in `unread` |
| `records` | yes | list, at most 5,000, each [listed](#listing) | every open record, each id once. Finished ones may be named too |
| `unread` |  | list, at most 5,000, each text, 1 to 200 characters | ids of the records this run saw but could not read. This listing never closes them, and they are not asked for |
<!-- end -->

<!-- table: listed -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text, 1 to 200 characters | the record's id |
| `fingerprint` | yes | text, 1 to 64 characters | the same fingerprint as in its `record.changed` |
<!-- end -->

Send one at least every hour. Send it in a request of its own. If you also send changes by yourself, as a connector with
a memory does, send those first. The run in which a listing is due always reads the source, so it is never `unchanged`.

**`complete` is `true` only when every open record the source has is named here.** That is for you to know:

- **A record you could not read, but whose id you know,** goes in `unread`. The listing may still be complete. The gateway
  leaves that record as it is, and the others can still be closed.
- **You cannot tell which records you missed,** because a page of results failed or a record has no id you can read: say
  `false`. Naming the ones you do know in `unread` is still useful.
- An id is in `records` or in `unread`, never in both. A record that the gateway set aside was read, so it is in `records`.

Results that come in pages can shift while you read, and a record then slips through between two pages. Read them in an
order that does not shift, such as by id, or say `false`. A source with more than 5,000 open records, or
whose listing is over 1,000,000 bytes, cannot send a complete listing. It names as many as fit and says `false`, and
must tell the gateway itself when a record is finished or gone.

### The answer to a listing

```json answer
{"results": [{"id": "77d09b52c1e84aa3", "status": "accepted", "send": [{"id": "150", "version": 1798220000}, {"id": "151"}],
  "closed": 1, "held": 0}]}
```

`send` names every listed record that the gateway does not have, has with another fingerprint, has closed by a listing,
or has as gone. A record that was only ever set aside is one it does not have. `send` leaves out a record whose last
accepted message arrived after `started_at`: what you read may be older than that message. The next listing settles it.
Send each one now:

- Read it again at the source first, if you can, so that you send what is there now.
- Use the higher of two versions: your own, and the `version` in `send`. That version may belong to a removal, and a
  lower one would be ignored.
- If the source no longer has it, leave it out. The next listing closes it.

<!-- table: asked -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text, 1 to 200 characters | the record's id |
| `version` |  | whole number | the version the gateway holds. Missing when it holds none |
<!-- end -->

### What a listing closes

An open record that is not in the listing is closed, because the source no longer has it open. The board takes it off
the open ones without saying that it was done. Three guards protect it:

1. **Only a complete listing closes anything,** and never a record it names in `unread`.
2. **Recent records are left alone.** That is every record the gateway got a message about after `started_at`, or in the
   five minutes before it, because two clocks may differ. So an old listing never closes a brand-new record.
3. **A large loss is held.** A listing that would close more than two records **and** more than 20% of the open records
   the gateway has from this source closes none. `held` says how many. A person or an agent on the board's side checks
   the source. They let it through, which closes those records, or drop it, which leaves them open until the next
   listing. You do nothing special: keep sending listings. When the records are back in the next one, nothing is held
   any more.

A listing that started before the last one used gets `older` and does nothing. One whose `started_at` is more than five
minutes in the future is set aside: the connector's clock is wrong.

A record that was closed this way opens again when you list it: the gateway asks for it, and what you send opens it, even
with the same version and fingerprint.

## `run.report`

Send one after **every** run, also a run with nothing new, and also one that failed before it could read anything.

| Field | Meaning |
| --- | --- |
| `outcome` | `good`, `partly_good`, `failed` or `off` |
| `records` | how many records the run read and Loopboard accepted |
| `unchanged` | `true` when the source had not changed, so nothing was read or sent. What the last run skipped still counts as skipped |
| `skipped` | the records left out, each `{"id", "reason"}` (1 to 200 characters each), at most the first 50 |
| `skipped_total` | how many were left out in all |
| `reason` | why a `failed` run failed, one line of at most 200 characters |
| `every_minutes` | how often the connector is scheduled to run (1 to 10080). Without it the board assumes 15 |
| `started_at` | when this run started, a [time](#text-and-times) by your own clock. A report of an older run then never replaces that of a newer one |

| Outcome | When |
| --- | --- |
| `good` | everything the source has was read and accepted |
| `partly_good` | some records were left out, the others arrived. Needs `skipped` or `skipped_total` |
| `failed` | the source could not be read, or Loopboard did not accept the run |
| `off` | switched off on purpose. It stays off until the next report with another outcome |

Never put a secret or a person's text in a reason.

### A report alone

`run.report` is the one message that may also be the whole request body, without a `messages` list:

```json message
{"contract": 1, "id": "5f0c1d6e2b7a4c39", "type": "run.report", "run": {"outcome": "good", "records": 42, "every_minutes": 5}}
```

The answer is then 200 `{"accepted": true}`, or 422 when the report is not in this format.

### A report that comes late

Send `started_at` if you can. When the last report used says that its run started later, this one gets `older` and changes
nothing. The two are compared only when both have the time, so a report without it is always used. A `started_at` more
than five minutes in the future is not compared: a wrong clock must not make a healthy source look quiet.

### What counts as a run

- A run reads the source. Looking only for commands is not a run and sends no report. Else a source would look healthy
  while nobody reads it.
- A connector that is called by its source the moment something changes still needs runs: you start an hourly check, and
  that is its run, so it says `"every_minutes": 60`. The live call sends its record and no report.
- Always send `every_minutes`, the same as in your declaration.
- `unchanged` is for a run that asked the source whether anything changed and heard no.
- `records` counts every record you read that the gateway has, also the ones that had not changed.
- When a page of results failed and you cannot tell which records were on it, name the page in `skipped`, such as
  `{"id": "page 3", "reason": "no answer"}`.
- A record that was set aside is left out, so it is in `skipped` and the run is `partly_good`.
- A report that could not be sent is dropped. Do not send it with a later run.

## What a connector must do

1. **One bad record costs only itself.** A record that cannot be read, or that is set aside, is named in `skipped`; the
   others are sent.
2. **A source that cannot be read at all is a failed run.** So is one in which no record can be read. It sends no listing.
3. **What a run could not read is never closed as missing.** Its listing names the record in `unread`. If the run cannot
   tell what it missed, its listing is not complete. An unreadable record is not gone.
4. **The report never changes the run.** When the report cannot be sent, the records still count.

## What the board does with it

Per source it keeps the **last report** and the **last good run** (`good` or `partly_good`). When a page is read:

| State | When |
| --- | --- |
| Good | the last good run is within the limit |
| Partly good | the same, and that run left records out |
| Quiet | no good run for three expected runs, and at least 15 minutes |
| Switched off | the last report said `off`, or the source's key was revoked |
| No report yet | it never reported. It is never quiet |

A source that runs every 5 minutes or faster is quiet after 15 minutes, one that runs every 15 minutes after 45.

## Commands

The owner's notes, answers and decisions wait at the gateway until your connector collects them. The connector hands
them to the agent or the tool at its side. Loopboard itself never writes into your source.

### Collecting

```json take
{"contract": 1, "limit": 5}
```

<!-- table: take -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `contract` | yes | `1` | the version of this format |
| `limit` |  | whole number, 1 to 50 | at most this many. Default 10 |
<!-- end -->

```json commands
{"commands": [{"id": "c_81f2", "kind": "note", "at": "2026-12-26T09:12:00Z", "expires_at": "2026-12-27T09:12:00Z",
  "lease": "b7e1", "lease_seconds": 300, "from": "human:owner", "record": "142", "text": "Please add a test.",
  "task": {"key": "DEMO-12", "summary": "Fix the export button"}}]}
```

<!-- table: command -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text, 1 to 64 characters, must match `^[A-Za-z0-9_-]+$` | the command's id. It is unique for good, so use it to recognise the command at the destination |
| `kind` | yes | text, 1 to 40 characters | what to do; see the table below |
| `at` | yes | time | when the owner gave it |
| `expires_at` | yes | time | do not act on it after this |
| `lease` | yes | text, 1 to 64 characters | code of this taking. Send it back in your reports |
| `lease_seconds` | yes | whole number, 1 or more | how long you hold it, counted from your request |
| `unsure` |  | `true` or `false` | `true`: an earlier run may have carried it out already |
| `from` |  | text | who gave it, `human:<name>` |
| `record` |  | text, 1 to 200 characters | your record it is about, by your own id |
| `about` |  | address | a record of another source it is about, such as the change to merge |
| `relay_to` |  | address | a record of another source whose agent should hear of it too |
| `text` |  | text, 1 to 2,000 characters | the owner's words |
| `answer` |  | object: [form_answer](#form_answer) | only for `answer`: what was chosen, by id |
| `task` |  | object: [task](#task) | the task it was given on |
<!-- end -->

- You **hold** each command for `lease_seconds`, five minutes. Nobody else gets it in that time. Take only as many as
  you can finish.
- You only get the kinds you [declared](#address-key-and-requests), oldest first. Of several commands for one record you
  get the next one only when the one before is `delivered`, `acted` or `not_sent`. One that is `unsure` also holds up
  the next, but if you cannot look, only until your hold on it ends.
- An empty list is a normal answer.

| `kind` | The owner wants | `text` |
| --- | --- | --- |
| `note` | the agent to read this and act on it or answer | always |
| `answer` | to answer your question `record` | the answer in words, always |
| `send_back` | the work done again | what to change, always |
| `revise` | something changed | what to change, always |
| `cancel` | the work stopped | sometimes |
| `merge` | the change `about` merged | sometimes |
| `close` | the change `about` closed without merging | sometimes |
| `validate` | each line of `task.done_when` checked, with what you saw | sometimes |

`record` is missing when the command is about something your source has no record of. Then `about` or `task` says what
it is about.

#### form_answer

Only for a question that you sent with a `form`. Without one, the answer is in `text`.

<!-- table: form_answer -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `form_version` | yes | text | the form's `version` when it was answered |
| `action` | yes | `accept`, `reject`, `respond` | `accept` or `reject` a `confirm` form, `respond` to a `questions` form |
| `ticked` |  | list, each text | with `accept`: ids of the ticked choices |
| `reason` |  | text | with `reject`: the reason |
| `questions` |  | list, each [answered_question](#answered_question) | with `respond`: the answers |
<!-- end -->

#### answered_question

<!-- table: answered_question -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text | the question's id |
| `options` |  | list, each text | ids of the chosen options |
| `text` |  | text | the typed answer |
<!-- end -->

#### task

<!-- table: task -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `key` | yes | text | the task's key |
| `summary` | yes | text | its title |
| `goal` |  | text | its goal |
| `description` |  | text | its description, shortened |
| `done_when` |  | list, each text | what must be true, one per line. `validate` asks to check these |
| `url` |  | text | its page on the board |
| `notes` |  | list, each an object | documents linked to it, each `{"title", "ref"}` |
<!-- end -->

### Carrying out a command once

You may get a command a second time: a run can stop after acting and before reporting. How to stay safe depends on what
you declared in `can_look_up`.

**If you can look at the destination** (`true`):

1. Look there for this command's `id`, for example in the text or in a request id you gave it. Do this every time.
2. If it is there, do not act. Report `delivered`.
3. If it is not there, check that it may still go: before `expires_at`, the record still open (or finished, when your source
   opens it again by itself for such a message), and at least a minute of your hold left. If the hold is too short, leave the command: a later run gets it. Otherwise act, and put the `id`
   with it. Give the action a time limit that ends before your hold does.
4. Report `delivered`.

**If you cannot look** (`false`):

1. Check that it may still go, as in step 3 above.
2. Report `unsure` **before** you act. If the answer is not 200, do not act.
3. Act, with the same time limit.
4. Report `delivered`. If this report is lost, the command stays `unsure`. It is not given to you again, so you
   never see `"unsure": true`, and a person decides.

If you do not know whether an action worked, report `unsure`.

### Reporting

```json command_report
{"contract": 1, "status": "delivered", "lease": "b7e1", "evidence": "comment posted", "link": "https://tracker.example/142#c9"}
```

<!-- table: command_report -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `contract` | yes | `1` | the version of this format |
| `status` | yes | `delivered`, `acted`, `waiting`, `unsure`, `not_sent` | what became of it |
| `lease` |  | text, 1 to 64 characters | the `lease` you got with the command. Needed for every status but `acted` |
| `evidence` | yes | text, 1 to 300 characters | one line that says what you saw or did |
| `reason` |  | text, at most 40 characters, must match `^[a-z_]+$` | needed with `waiting` and `not_sent`; see the lists below |
| `link` |  | text, at most 500 characters, must match `^https?://\S+$` | web page of what it became |
| `ref` |  | text, 1 to 100 characters | your own id for what it became |
| `reply` |  | text, 1 to 4,000 characters | with `acted`: what the agent answered |
| `reply_by` |  | text, 1 to 100 characters | with `acted`: who answered |
<!-- end -->

| `status` | Say it when | What happens next |
| --- | --- | --- |
| `delivered` | it reached the agent or the tool | it is not given out again |
| `acted` | the agent acted on it or replied. You may skip `delivered` | it is finished |
| `waiting` | it certainly did not go, and may work later | your hold ends, and the next run gets it again |
| `unsure` | it may have gone | you keep your hold. If you can look, a later run gets it with `"unsure": true` |
| `not_sent` | it will not go | it is finished, and the owner sees why |

- `waiting`, `unsure` and `not_sent` count only while you hold the command. Later, or with another `lease`, you get 409.
- `delivered` and `acted` always count, because they say what really happened.
- A repeated report changes nothing and gets 200.
- The answer says where the command stands now: `{"status": "delivered"}`.

**Reasons for `waiting`:** `source_down`, `login_refused`, `agent_busy`.

**Reasons for `not_sent`:** `agent_paused`, `agent_off`, `record_paused`, `record_done`, `record_canceled`,
`record_not_found`, `already_answered`, `question_gone`, `question_changed`, `text_not_allowed`, `too_old`,
`unknown_command`, `refused`.

Another word in the same style is allowed when none of these fits. The board then shows your `evidence`.

**After 24 hours** a command that nobody carried out becomes `not_sent` by itself, with `too_old`. One that is `unsure`
does not: it may have gone.

**A kind you do not know:** report `not_sent` with `unknown_command`.

### Replies

An agent often replies hours later. `GET /commands/delivered` lists your commands of the last 14 days that are
`delivered` and not yet `acted`, so you need not remember them. To wait longer for a reply, keep the command's id
yourself. When you find the reply, report `acted` with `reply` and `reply_by`. This report needs no `lease`, and it
counts after the 14 days too.

<!-- table: delivered_command -->
| Field | Needed | Holds | Meaning |
| --- | --- | --- | --- |
| `id` | yes | text | the command's id |
| `kind` | yes | text | what it was |
| `record` |  | text, 1 to 200 characters | your record it was about |
| `delivered_at` | yes | time | when you reported it as delivered |
| `link` |  | text | the `link` you reported |
| `ref` |  | text | the `ref` you reported |
<!-- end -->

## How the format changes

- **Version 1 can grow.** New optional fields, link types and command kinds may be added. The gateway ignores a field it
  does not know and names it in `ignored`. You ignore what you do not know in an answer.
- **A new kind or state is different:** a gateway that does not know it sets the record aside. So the gateway learns it
  first.
- **After the gateway learns a field,** it asks for nothing by itself. Wait until `ignored` no longer names the field,
  then raise the number in your [fingerprints](#fingerprints) to have every record sent again. If you raise it too
  early, the field is missing on records that do not change.
- **A change that would break a connector becomes version 2.** `contract` says which one a message uses. The gateway
  takes both until every connector has moved.

## Limits

| What | Limit |
| --- | --- |
| messages in a request | 100 |
| size of a request | 1,000,000 bytes |
| records in a listing | 5,000 |
| commands collected at once | 50 |
| hold on a command | 5 minutes |
| a command waits | 24 hours |
| message ids are remembered | 30 days |
| requests | the gateway may slow down one source with 429, without touching the others |
