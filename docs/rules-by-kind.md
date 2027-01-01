# Rules that ask for the kind

Until issue #83 the board's rules named products: "is this from GitHub?" Now they ask what a record **is**, with the kinds of the
[contract](contract.md), and what its source can do. So a new source needs no change here.

Line numbers are those of the code before the change, commit `87a212f`.

## Where the answer comes from

- A record that came through the [gateway](gateway.md) says its kind itself. It is stored in `items.record_kind`.
- The sources that post to `/api/ingest` send no kind. One table gives it to them: `TODAY` in `worker/src/loopboard/kinds.py`. It is
  the only place in the Worker that knows a source by name.
- The Worker tells the screens (`kind`, `agent`, `acts`, `queue`; [api.md](api.md#kinds)). A screen never works it out.
  `web/src/sourceWords.ts` is the one file there with names, and only for words such as "PR".
- A source that moves to the gateway keeps its words (`kinds.words`), and nothing else of its old connector (`kinds.of`).

| Source today | Kind | What else a rule may ask |
| --- | --- | --- |
| `github` | `change` | accepts every command. An answer is posted to it |
| `github-issues` | `request` | |
| `kanban` | `work` | accepts every command, shows its agent working, its cards are decided by the owner, an answer is posted to it |
| `orca` | `work`; one agent's session is a `run` | accepts every command, shows its agent working, names the one request it was made for |
| `paperclip` | `work` | accepts messages only, does not show its agent working, its question cards travel on the record, its ids are the keys |
| `hermes-asks` | `question` | is answered on the board |
| `asks` | `question` | the filing rule may read it |
| `hermes-threads` | `follow_up` | |
| `wiki` | `context` | sends a project's notes and no records |
| any other name on `/api/ingest` | `work` | nothing: there is none today |
| any source on the gateway, whatever its name | what the record says | shows its agent working, once it has sent a sign of life. What it accepts is what it declared (`runner_queue._takes`), and the gateway carries it there |

`worker/tests/test_no_source_names.py` and `web/src/sourceWords.test.ts` fail when a new rule names a product.

## Server rules

| Before | The rule | It asks now |
| --- | --- | --- |
| `autofile.py:27`, `autofile_match.py:182`, `:201` | a question is not filed by its text | `kinds.filed_by_text` |
| `autofile_match.py:240` | which task has the issue a pull request closes | kind `request` |
| `autofile_match.py`, `_issues` | the issues a record and a task belong to | kind `request`, and the one issue an item links |
| `autofile_match.py:242` | which tasks have a pull request on this branch | kind `change` |
| `card_answers.py:27`, `:137`, `:141`, `:179`; `cards.py:15` | whose question cards may be answered here, and the queue the answer waits in | `cards_on_record`, `kinds.CARRIED` |
| `card_facts.py:29` | the pull requests on a card's bar | kind `change` |
| `card_facts.py:37` | a question's own change is no "last change" | kind `question` |
| `card_facts.py:54`; `heartbeat.py:14`, `:48`; `reads.py:848`, `:909`; `status.py:16` | whether an agent works, and which changes are only its sync | `kinds.seen_working` |
| `decisions.py:228` | how a question found its task | `link_how` of the source |
| `decisions.py:237`, `:239`; `reads.py:787`-`:796` | which record a target such as `github:a/b#7` names, and whether it is answered there | `kinds.target_refs` |
| `decisions.py:247` | where the answer to a task's question is posted | `posted_to` |
| `derive.py:92`, `:105`, `:268`; `epic_state.py:40` | a question is no work | kind `question` |
| `derive.py:98`-`:119`, `:146`; `epic_state.py:27`, `:42` | an issue nobody started is not work yet | kind `request` |
| `derive.py:140`, `:143`, `:165`; `reads.py:442`, `:1054`, `:1408`, `:1927` | open pull requests, and what waits for them | kind `change` |
| `derive.py:171`; `reads.py:1045`, `:1059` | a card that the owner decides about | `decided_as_card` |
| `derive.py:197`, `:205`, `:226` | an issue assigned to the owner, and its question card | `asks_when_his`, `cards_on_record` |
| `evidence.py:26`, `:67`-`:71` | which work must show evidence | `kinds.agent_work` |
| `evidence.py:63`, `:77`, `:96` | the issue and the pull request that count as evidence | kinds `request`, `change` |
| `filing_format.py:41` | an owner that is only a connector's name | `kinds.only_a_source` |
| `filing_format.py:138` | an open pull request must name its work | kind `change` |
| `ingest.py:314`, `:597`-`:613`, `:659`; `issue_links.py:9`, `:20` | an item shares the task of the one issue it was made for | `one_request` |
| `ingest.py:725`-`:746`; `reads.py:1548`, `:1550`; `writes.py:383` | a pull request's task takes the text of its issue | kinds `change`, `request` |
| `task_fill.py` (new) | a task made from silent work takes the text of its issue | kinds `change`, `request`; the issue the item links |
| `derive.py`, `worked_by` (new); `reads.py`, `_sync_change` | who a task waits on while a worker runs; a worker's owner is its item's | kind `run` |
| `derive.py`, `merge_need`, `waits_with_change` (new) | what an open pull request needs before a merge, and who a task waits on meanwhile | kind `change` |
| `closed_waits.py` (new) | who an open task waits on once the record that named the owner is closed | kinds `work`, `run`, `request` |
| `epic_evidence.py` (new) | a task takes the epic of the request it was made for, closes or is part of | kinds `change`, `request` |
| `ingest.py:768`-`:821` | a question finds its task by the chat or session it was asked in | `one_request`, `kinds.CHAT`, `kinds.RUN` |
| `ingest.py:862`-`:881` | an answer found on an item closes the question | `one_request`, `kinds.ANSWERS` |
| `ingest.py:911`-`:950` | a question that names a card, a pull request or an issue | `kinds.sql_today` |
| `ingest.py:1027` | a question that names an issue by its key | `ids_are_keys` |
| `reads.py:113`, `:125`-`:132` | an issue named by work without a link to it | kinds `request`, `question`, `follow_up` |
| `reads.py:211`; `worktype.py:108`, `:113` | records whose id holds a repository; the type of a change | kinds `change`, `request` |
| `reads.py:781` | the link to a chat topic | `kinds.TOPIC` |
| `reads.py:1017`; `status.py:67`; `waits.py:20` | words: "Orca item", "scheduled" | `kinds.noun`, `kinds.place`, `wait` of the source |
| `status.py:74`, `:80` | the state of a pull request and of an issue in words | kinds `change`, `request` |
| `runner_queue.py:42`, `:68`-`:93`, `:139`, `:145` | which queue takes a command, and what it calls the record | `kinds.queue`, `kinds.queue_target` |
| `runner_queue.py:43`, `:83`, `:94`, `:147` | work the board only follows | `kinds.tracked` |
| `runner_queue.py:107`, `:114` | an issue that takes a note | `kinds.takes_notes` |
| `runner_queue.py:59`, `:193` | whose status a task shows that no queue reaches | followed work, then `change`, then `request` |
| `runner_queue.py:123`, `:138` | a pull request with Merge, Send back and Close | `kinds.reviewed_here` |
| `runner_queue.py:44`, `:148`, `:184`, `:352` | where a command about work goes that no queue holds | `kinds.FALLBACK`, `kinds.ANSWERS` |
| `routes/decisions.py:82`-`:127` | whether an answer was given on the board or in a chat | `kinds.ON_BOARD`, `kinds.IN_CHAT` |

Added since: `derive._asks_when_his` leaves the asking to the question a gateway record names (`asks_by_code`); `record_links._one_task` keeps two pieces
of work of one source that share a change on a task each; `kinds.numbered` says whose work a text calls by its number ("Item 12"), also after
its source moved. What is not live yet and what its connector must read again (`not_live.py`, issue #119) ask for kind `change`.

## Screen rules

| Before | The rule | It asks now |
| --- | --- | --- |
| `brief.ts:36`; `activityRow.ts:32`; `TaskActivity.tsx:46` | what counts as a pull request | `kind` |
| `activityRow.ts:27` | which records are called by their number | `kind` |
| `brief.ts:73`; `nudge.ts:21`; `rowSign.ts:30`; `cardFacts.ts:55` | whether an agent works | `agent` |
| `cardFacts.ts:23` | "issue only" on a card | `kind` |
| `rowSign.ts:104` | whether a queued note has a record to go to | `queue` |
| `runnerQueueCopy.ts:6` (used at `TaskDetail.tsx:86`) | which tasks ask what may be sent | `acts` |
| `AnswerControls.tsx:93`; `TaskDetail.tsx:242` | a question with one button to its page | `page` |
| `AskedIn.tsx:10` | the link to a chat topic | whether the place has a `topic` |
| `taskActions.ts` (new) | which actions work of a gateway source shows | `declared` of the queue answer. They work as any other |
| `sources.ts:46` | "Project notes may be out of date" | `notes_only` |
| `nudge.ts:61`; `taskActions.ts:61` | which source follows the work | `source` of the queue answer |
| `activityRow.ts:146`; `cardFacts.ts:35`; `decisionCopy.ts:59`; `pendingSend.ts:67` | a question nobody can answer by a code | `canReply` |
| `format.ts:106`, `activity.ts:64`, `activityRow.ts:24`, `nextUp.ts:5`, `NeedsInput.tsx:4`, `TaskDetails.tsx:19`, `decisionCopy.ts:66`, `runnerQueueCopy.ts:66`, `sources.ts:14` | words only | `sourceWords.ts`; a source without words there reads by its kind |

## Names that stay, and why

| Where | Why |
| --- | --- |
| `kinds.TODAY`, `RUNNERS`, `CARRIED`, `FALLBACK`, `ANSWERS` | the one place that gives today's sources their kind and their queue. A queue's name is also in tokens and in stored messages |
| `ingest.py` through `kinds.sql_today` | texts that name "PR 7" or a card's id mean today's sources. A gateway source links by address instead |
| `decisions.py:17`, `:26`, `:33` | words that are stored: where a question was asked, how it was answered, what its target is. Reads show the contract's words for a gateway source |
| `routes/runners.py:224`-`:248`, `reads.py:983`, `:985`, `runner_queue.py:281`, `:326`; `paperNote.ts`, `cardAnswer.ts`, `format.ts:185` | the queue with a delivery script. Its route, its token and its reasons for not sending are its own. It ends in slice 7 |
| `app.py` | settings of the owner's deployment |
| `source_text.py` | headings that agents write in their texts |
| `routes/mcp.py:241` | the board's own name |
| `types.ts` | the stored words above, as types |
| `activity.ts:24` | spells names of agents and scripts right: `github` as "GitHub" |
