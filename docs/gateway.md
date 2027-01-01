# The gateway

Connectors send to the gateway, and the gateway passes each change on to the board. It is a Worker of its own with a database
of its own (`gateway/`), so sources keep delivering while the board is down or a release broke it. What a connector sends and
gets back is in [contract.md](contract.md). This page is about what is behind that.

A source comes over by itself, with a way back: [moving.md](moving.md). Until it does, its connector sends to `POST /api/ingest` as before.

## In short

1. A request is checked, worked out in memory, and stored in one transaction. Only then comes the answer.
2. Right after the answer the stored messages go to the board. Once a minute the gateway passes on whatever is left.
3. The board uses each message once. Per record it keeps the number of the last message it used, and writes that number in the
   same transaction as the change. A message that comes twice, or after a newer one, changes nothing.
4. The gateway marks a message as used when the board says so. Until then it waits.

The gateway knows no product. A source is a row in its database, with a key.

## When something goes wrong

| What happens | What the gateway does | Test in `gateway/tests/test_failures.py` |
| --- | --- | --- |
| Same message twice | gives the first answer again and stores nothing | `the_same_message_twice` |
| Messages in the wrong order | an older version changes nothing | `messages_in_the_wrong_order`, `a_newer_message_overtakes_one_that_is_retried`, `gone_overtakes_the_change_before_it` |
| It stops after storing | the minute check passes the message on | `stopped_after_storing` |
| The board used a message, but its answer was lost | sends it again, and the board sees that it has it | `confirmation_from_the_board_lost` |
| The board is down | messages wait. No try is used up | `board_down_for_a_while` |
| One record can't be used | sets it aside with the reason. The others go through | `one_record_the_board_cannot_use`, `a_record_the_gateway_cannot_use` |
| One record fails for another reason | tries again after 1, 5, 15 and 60 minutes and 6 hours, then sets it aside | `a_temporary_error_on_one_record` |
| One record makes the board stop | sends that batch one by one, so only that record fails | `a_record_that_breaks_the_board_does_not_stop_the_others` |
| Its own database refuses a write | answers 503 `not_stored`. The connector sends it again on its next run | `the_gateways_own_database_refuses_a_write` |

To tell a bad record from a board in trouble, the gateway asks the board after a failure whether it can write at all
(`probe`). If it can't, everything waits.

Each source is passed on by itself, all at the same time, so a slow or failing one holds up nobody. A source may send 300
requests a minute; above that it gets a 429.

## What stays, and for how long

| | How long |
| --- | --- |
| A used message, whole | 30 days. Its id is known that long, so the same message is recognised that long |
| A message set aside | until it is solved: a later message about the same record is accepted, someone presses Try again and it works, or someone dismisses it |
| A message that was dismissed | 30 days after that. What was dismissed about each record is remembered for good |
| A message that waits | until the board has used it |
| What the gateway holds of a record (id, version, fingerprint) | for good |
| Commands, and who decided what on the Sources page | for good |

## Set aside and held

The Sources page shows both, under their source. An agent does the same with a token of scope `write`
([api.md](api.md#get-apiingestgateway)):

- **Set aside:** *Try again* sends the message once more. Never over something newer.
  *Dismiss* takes it off the page and changes nothing on the board. A newer version of the record still arrives. The same or an
  older version that still can't be used does not bring the notice back. Without a readable version, the same reason counts as the
  same fault, until a message about the same thing can be used again.
- **Held:** a full list from the source would close more than two records and more than 20% of the open ones. *Close* lets it
  through for exactly the records that were shown, except any that changed since. *Keep them open* drops it. The next full list
  that is just as short is held again. If the records turn up again, the hold goes away by itself.

First look at the source: did somebody clear it out, or did the connector read only a part?

## Sources and keys

`gateway/scripts/make_source.py` prints the SQL for a new source from its declaration, for a second key, and for switching a
source off or on. It prints the key once; the database holds only its fingerprint. To change a key: add the second, let the
connector use it, then set `revoked_at` on the first.

A source that is switched off here reads "Switched off" on the board too, and is never called quiet. The board asks each time it
is read. When the gateway does not answer, it goes on with what it last knew.

## Deploy

`.github/workflows/deploy-gateway.yml` deploys the gateway, and nothing else does. It is started by hand, from `main`, and stops
unless the tests and the acceptance check passed on that commit. A push never starts it, and it never touches the board.

`gateway/scripts/commit_passed.py` looks for one run of `ci.yml` on that commit with the jobs `test` and `acceptance` both green.
`acceptance` collects the three acceptance scripts. On `main` both are usually skipped, because the commit passed on its branch; the
branch's run is then the one that counts. A run started by hand counts here, but not for skipping tests on `main`.

```bash
gh workflow run deploy-gateway.yml --ref main -f mode=dry-run   # lists the migrations, builds, changes nothing
gh workflow run deploy-gateway.yml --ref main -f mode=deploy
```

`scripts/deploy-gateway-ci.sh` checks the private config, logs a restore point and applies the pending migrations, deploys, and then
asks the live address without a key: it must answer 401.

- **Address:** `loopboard-gateway.<domain>`, one level under the main domain, as a custom domain. No login page may stand before it:
  connectors have only a key.
- **Private config:** the secret `LOOPBOARD_GATEWAY_WRANGLER_LOCAL` in the `production` environment, made with
  `python3 gateway/scripts/private_config.py make --database-id <id> --address loopboard-gateway.<domain>`. It may differ from
  `gateway/wrangler.jsonc` only in those two values; anything else is refused before the first call to Cloudflare.
- **Token:** the environment's `CLOUDFLARE_API_TOKEN`, the one the board uses. It needs, on the account, *Workers Scripts: Write*
  (in Cloudflare's newer roles *Workers: Admin* for the whole product, because the first deploy creates a Worker) and *D1: Write*,
  and on the zone *Workers Routes: Write* and *Zone: Read*. That is what a board deploy with a custom domain and migrations needs
  too, so nothing is added, unless the token was limited to one Worker. To check it without showing it: Cloudflare dashboard, *Manage
  Account*, *Account API tokens*, open the token; it lists the rights, never the value.
- **Undo:** `npx wrangler rollback --name loopboard-gateway` puts the version before back. The first deploy has none: take the
  Worker away with `npx wrangler delete loopboard-gateway`. Messages stay in the database.

`gateway/scripts/trial.py` sends from a made-up source for a day, and reads both databases to say GOOD, LOOK or GO BACK.

## Run it here

- `bash scripts/acceptance-gateway.sh` starts both Workers with fresh local databases. It runs the contract kit and the example
  connector, then stops the board and the gateway in turn. It must print `GATEWAY ACCEPTANCE PASS`.
- `cd gateway && uv run --python 3.13 pytest -q` is the fast half, on a stand-in for the database.
- `cd gateway && uv run --python 3.13 python scripts/measure.py profile.json` replays a day and counts the written rows.

`src/kit_main.py` holds the kit's test address, which can delete everything. Only the local run uses it; `src/main.py` does not
import it, and a test checks that.

## Between the two Workers

They call each other over service bindings, never over a public address:

| From | Binding | Entrypoint | Methods |
| --- | --- | --- | --- |
| gateway | `BOARD` | `FromGateway` in `worker/src/main.py` | `take_in`, `outcomes`, `probe` |
| board | `GATEWAY` | `FromBoard` in `gateway/src/main.py` | `overview`, `switches`, `try_again`, `dismiss`, `held`, `give` |

The board runs without `GATEWAY`; the Sources page then shows no part of the gateway. A Worker can be bound only to one that is
there already, so the board is released first, then the gateway, then the board once more with the binding.

## On the board

The board asks what kind a record is, never which source it came from. [rules-by-kind.md](rules-by-kind.md) lists every rule.

| Kind | On the board |
| --- | --- |
| `work`, `run` | a linked item. Its sign of life and wait show on the task. The task page says where the work stands, with its link |
| `change` | a pull request on the task: open, merged, live |
| `request` | an issue. It counts as work once somebody has started it |
| `question` | a question of its own, in Needs you while it is open. With a `form` it is answered on the board ([Answers](#answers)), else at the source, through its `url` |
| `follow_up` | goes on the task of what it is about, else on the task of the source's `catch_all` record |
| `context` | the project's notes. A project has one page of notes, from whichever source sent them last |

**What is left out is gone.** A record says everything it knows. A part it leaves out is emptied on the board (`text`, `done_when`,
`change`, `sign_of_life`, `wait`), unless the record names it in `not_read`: then the old value stays. A task whose text a person
changed keeps that text.

**Links** work whichever record comes first. They are worked out when a record arrives, and again every 15 minutes, because sources
that do not use the gateway bring records too. A record of such a source is found by its page, if only one record has it.

- `delivered_by`, `delivers`, `worked_by`, `requested_by`: a record without a task goes on the task of the others. If they are on
  different tasks, it waits in Unfiled for a person. A record that has a task is never moved.
- A follow-up goes to the first record it is `about` that has a task.
- A question goes on the task of what it is `about`, else of the place it was asked in, else of a record that `asks` it. One with no
  project and no such record waits in Unfiled, not in Needs you, until it has a place. So send its `project` if you know it.
- Links across projects count, but not `delivered_by` and `delivers`: a record that came with a project is not taken out of it by a change, for one
  piece of work may list the changes of many projects. What a person has ignored stays ignored.

**Answers** found at a source close the question they name, once. The first one to reach the board counts. An answer that comes before its question
waits for it. An answer to a card of a source that settles its cards itself is kept and changes nothing.

### What the board refuses

The format allows these, but the board can't use them. Such a record is set aside with the reason, and the source's other records go on.

| Limit | Reason |
| --- | --- |
| `project` of a `context` must be on the board | notes need a project |
| the `code` of a question must not belong to another source's question | an answer would reach the wrong one |
| a question keeps its first `code` | people may have it in a chat already. Ask under a new code as a new record |
| a time must not be more than an hour ahead | the clock at the source is wrong |

These are shortened or left out, and the record is used:

- An unknown `project`, `epic` or `task` is left out. The record then waits in Unfiled for a person.
- The first 6 choices are shown, each as one line, `label: note`, of at most 80 characters. The page of the question has them all.
- An answer longer than 300 characters is cut. The source keeps the whole text.

## Answers

A question that came with a `form`, from a source that declared `answer`, is answered on the board (`worker/src/loopboard/source_answers.py`).
Every other question shows its choices, says where it is answered, and links there.

1. **He presses Send.** The board works out the command's id from the question, its form's version and the try, and gives the
   command to the gateway (`give`). The gateway keeps the only line. Only after its yes does the board mark the question as answered.
2. **The connector collects it** once, acts, and reports.
3. **The gateway tells the board** (`outcomes`) right after the report, and every minute until the board confirmed that very change
   (`rev`, `told`). It sends the whole command along, so a board that failed right after step 1 still learns what was given.
4. **The board** closes the question, or opens it again with the reason, and writes a line in the task's history for each step.

| What goes wrong | What he sees | Test in `gateway/tests/test_answers.py` |
| --- | --- | --- |
| Send is pressed twice | one answer | `send_pressed_twice` |
| The gateway is away | the page says so and keeps his choice. The question stays open | `the_gateway_is_away` |
| The gateway took it, but its reply was lost | he presses again: the same id, so the same answer. With another choice, the first one stands and he sees which | `the_reply_of_the_gateway_is_lost` |
| The board fails right after giving it | the report brings it | `the_board_failed_right_after_giving_it_and_learns_it_from_the_report` |
| It was not sent | the question is open again, with the reason | `not_sent_the_question_is_open_again_and_says_why` |
| Nobody knows whether it arrived | it stays off Needs you, and the task says so. When the source closes the question, that counts | `unsure_...` |
| The question changed, or was answered there first | the new question is open, or the answer there is shown | `the_question_changed_...`, `the_question_was_answered_there_first` |
| Nobody collects it for 24 hours | the question is open again | `nobody_collects_it_for_a_day` |
| An answer called not sent had arrived after all | it counts. A newer one that nobody holds is taken back | `an_answer_thought_lost_...` |
| The source is switched off | the page says so and keeps his choice | `the_source_is_switched_off` |

A report that an older answer did **not** arrive never touches a question he has answered since. A report that it **did** arrive counts,
because the source has that answer now: the newer one is taken back if nobody holds it yet, and the task's history shows it as not
sent, "already answered there". So the board shows what the source has.

`commands.py` holds the part that is not about answers: giving a command, its lines of history (`task.message_queued`, `_waits`,
`_delivered`, `_acted`, `_not_sent`, each once per command) and the task page's list, which is read from those lines. Every kind of command can use it.

## What he sends

Nudge, Ask to validate, Send back, Ask for revision, Cancel, Merge and Close on a task go to the source that has the work, when that
source declared the command (`note`, `validate`, `send_back`, `revise`, `cancel`, `merge`, `close`). An action it did not declare is not shown.
The buttons and their words are those of the board's own queue, which such a source no longer uses: the board gives each message to
one of the two, never to both.

- **To whom:** the record of work on the task, the task's own first, then the newest open one. What is said to one run of an agent goes to
  the work it is for. Merge, Send back and Close on a pull request go to the open work behind it, with the pull request's page in `about`; if its
  source does not merge, they go the way they went before.
- **Once:** the gateway takes it first, and only then the task says that it is queued. The id is worked out from what it says and how often
  exactly that was sent before, so pressing again after no reply is the same message.
- **What became of it:** lines in the task's history, as for an answer, and one row in `source_messages` for the lists that ask what is on its way.
  One that did not go, or waits for a reason, has a panel on the task with that reason.

Tests: `worker/tests/test_source_messages.py`, and with a real connector `sources/orca/tests/test_commands.py`.

## A record that waits for something

A source sends only what changed. So a record that names a task, an epic or a project the board does not have yet is kept as it came
(`record_waits`) and used once more when that is there, every 15 minutes, for every source. The same holds for a record made for a request
that is not here yet: it waits 45 minutes for it and then gets a task of its own. What a person filed or ignored is never touched, and a newer
message about the record wins. Test: `worker/tests/test_moving_source.py`.

## What a source looks like after it moved

It keeps its own name, icon and words everywhere: "Orca item 7", "PR #7", "Reply in Telegram with". Those go by its name, in
`web/src/sourceWords.ts` and the words in `worker/src/loopboard/kinds.py`; no rule does. What came through the gateway is marked
`via gateway`, only where someone looks for a fault: a task's Links rows, the line that says where a question was asked, what became of
an answer, and the Sources page. Each of those names the record by its source's own id and links to its page. Once every source has moved the
mark says nothing new: delete `web/src/components/Via.tsx` and its uses.

`worker/tests/test_moved_words.py` and `web/src/moved.test.tsx` send the same work of each of today's sources both ways and compare every
word on the screens. The few that differ are listed in the second file, with the reason.

What the words expect of a connector that moves:

- `asked_in.kind` says `chat` and `topic`, not whose. For `orca`, `asks` and `hermes-asks` the board reads them as an Orca chat and a
  Telegram topic, which is all they send today. A second chat tool there needs a word of its own in the contract first.
- A question links `about` its record. Without that the marks name the question's own id.
- `asked_in.address` holds the web address of a Telegram topic, so its line stays a link. An Orca item or chat has no web address: its line
  names the number and is no link, as today.
- A reply in Telegram with a question's code reaches the asking agent as before, but the report of it to
  `/api/decisions/{code}/answer` is refused for a question on the gateway (`answer_at_source`). The board then hears of the answer with
  the source's next record, so the asks connector must send an answered question at once.
- An answer to Paperclip "usually" goes "within a minute or two" and a reply of its agent shows on the task: its connector must keep both true.
- A record's name on the board is `shown_as`, else its `id`. An old script stored it under that name, so the day it moves it is the same row; a
  name it had before (an item that changed bot) is found through its addresses of the form `<source>:<name>`.
- A question still asked the old way finds its work by the address `chat:<id>` or `run:<id>` of the place it was asked in, by a link `asks`, or by
  `asked_here` when its code was not written down.
- Work that names the question it waits for asks nothing by itself: after his answer the agent has the next step.
- Before Paperclip moves, the question cards today's connector left open must close. They have other ids than questions of the contract, so a
  question open on that day would stand there twice.
