# Where today's fields go

Every field that a connector sends or reads today, and its place in the [contract](contract.md). It is for moving the present
connectors. If you write a new one, you do not need this page. A test keeps the list complete.

"Changed" means that the value itself is written differently. "Fits badly" means that the place works but asks something of the
connector, or loses something; the reasons are [at the end](#what-fits-badly).

## A request

| Field today | Place in the contract |
| --- | --- |
| `source` | dropped: the key says who is sending |
| `items` | `messages`, one `record.changed` each |
| `contexts` | `messages`, one record of kind `context` each |
| `still_open` | `listing`, now with fingerprints and `started_at`, and sent apart from the records |
| `switches` | none yet, like its parts [below](#the-list-of-switches). Only the GitHub connector sends it, straight to the board |

## An item

| Field today | Place in the contract |
| --- | --- |
| `external_id` | `record.id` |
| `former_ids` | none. A connector for the gateway picks an id that stays when the item changes hands, and sends the name people see in `record.shown_as`. While its source moves, the names the board may still have are in `record.addresses`, as `<source>:<name>` |
| `title` | `record.title` |
| `url` | `record.url`; the item's own page is also in `record.addresses` |
| `status_category` | `record.state`, the same seven words |
| `raw_status` | `record.source_state` |
| `owner` | `record.owner` |
| `waiting_on` | `record.waits_on` |
| `blocked_reason` | `record.blocked_reason` |
| `next_step` | `record.next_step` |
| `project_key` | `record.project`. An unknown key no longer refuses the request |
| `epic_key` | `record.epic` |
| `task_key` | `record.task` |
| `last_activity_at` | `record.last_activity_at`. It also decided which of two messages is newer; `record.version` does that now |
| `merged_at` | `record.change.merged_at` |
| `live_at` | `record.change.live_at` |
| `change_scope` | `record.change.scope` |
| `merge_state` | none yet. A pull request from the gateway reads as one whose state could not be read, unless it is a draft or waits on an agent or on CI |
| `release` | none yet. A pull request from the gateway reads by the rule from before: merged and not live waits for the release of the project it is in |
| `question` | `record.question.text` |
| `answer_how` | `record.question.how_to_answer` |
| `reply_code` | `record.question.code` |
| `decision` | `record.question`, field by field below |
| `own_task` | `record.own_task` |
| `task_description` | `record.text`. The line "Created from ..." is dropped: the board can write it |
| `task_done_when` | `record.done_when` |
| `claims` | `record.links`: `delivered_by`, `delivers`, `worked_by` or `requested_by`. Changed: an address instead of `<source>:<id>` |
| `decision_codes` | `record.links`: `asks` to `code:<code>` |
| `asked_codes` | `record.links`: `asks` with `in`. **Fits badly** (1) |
| `own_chat` | `record.addresses`: the chat's address. **Fits badly** (2) |
| `decision_answers` | `record.answers`, field by field below |
| `uncoded_asks` | `record.asked_here`. Changed: each has an address, and his answer to it is in `record.answers` with that address |
| `task_refs` | `record.refs` |
| `branch` | `record.change.branch` |
| `closes` | `record.links`: `closes`. Changed: the address of the request instead of its number |
| `labels` | `record.labels` |
| `body` | `record.text`. **Fits badly** (3) |
| `progress` | `record.progress`, field by field below |
| `beat_at` | `record.sign_of_life.at`. **Fits badly** (4) |
| `beat_note` | `record.sign_of_life.note` |
| `beat_idle` | `record.sign_of_life.idle` |
| `wait` | `record.wait`, field by field below |
| `follow_up` | `record.kind`: `follow_up` |
| `about` | `record.links`: `about`. Changed: addresses |
| `cards` | one record of kind `question` for each, with a link `about` the item. **Fits badly** (5) |
| `settled_cards` | the same `question` record, sent again with its answer and `status` |
| `standing` | `record.catch_all`. **Fits badly** (6) |

## A decision on an item

| Field today | Place in the contract |
| --- | --- |
| `task` | `record.task` or `record.epic` of the question |
| `options` | `record.question.options`. Changed: each has an `id` and a `label` |
| `pick` | `record.question.pick`. Changed: always the choice's `id` |
| `target` | `record.links`: `about`. The value `thread` is dropped: an answer always goes back to the connector that asked |
| `status` | `record.question.status`, the same seven words |
| `answer` | `record.question.answer` |
| `answered_by` | `record.question.answered_by` |
| `answered_via` | `record.question.answered_via`. Changed: `board`, `chat` or `source`, where today's two words name products |
| `answered_at` | `record.question.answered_at`. Changed: a written time, not a number |
| `created_at` | `record.question.asked_at`. Changed: a written time |
| `closed_at` | `record.question.closed_at`. Changed: a written time |
| `outcome_evidence` | `record.question.outcome` |
| `context` | `record.question.details` |
| `context_source` | `record.question.details_from` |
| `context_drafted` | `record.question.details_drafted` |
| `optional` | `record.question.optional` |
| `asked_in` | `record.question.asked_in` |

| Field of `asked_in` | Place in the contract |
| --- | --- |
| `kind` | `asked_in.kind`. Changed: `chat`, `run`, `topic` or `job`; today's words name products |
| `name` | `asked_in.name` |
| `ref` | `asked_in.address`. Changed: an address |

## Small parts of an item

| Field of `asked_codes` | Place in the contract |
| --- | --- |
| `code` | the link's `to`, as `code:<code>` |
| `chat` | the link's `in`, as an address |

| Field of `decision_answers` | Place in the contract |
| --- | --- |
| `code` | `answers[].to`, as `code:<code>` |
| `text` | `answers[].text` |
| `at` | `answers[].at`. Changed: a written time |
| `by` | `answers[].by` |
| `ref` | `answers[].id` |

| Field of `progress` | Place in the contract |
| --- | --- |
| `ref` | `progress[].id` |
| `at` | `progress[].at` |
| `by` | `progress[].by` |
| `kind` | `progress[].kind` |
| `text` | `progress[].text` |

| Field of `wait` | Place in the contract |
| --- | --- |
| `until` | `wait.until` |
| `event` | `wait.event` |

## A question card

Each card becomes a record of its own, so `question` below means `record.question` of that record.

| Field of `cards` | Place in the contract |
| --- | --- |
| `id` | `record.id` |
| `kind` | dropped: it is the source's own word, and the connector can look it up by the id |
| `question` | `question.text` |
| `answer_how` | `question.how_to_answer` |
| `context` | `question.details` |
| `url` | `record.url` |
| `asked_at` | `question.asked_at`. Changed: a written time |
| `buttons` | `question.options` |
| `link_only` | dropped: a question without `options` and `form` is one that is answered at its page |
| `form` | `question.form` |

| Field of `buttons` | Place in the contract |
| --- | --- |
| `id` | `options[].id` |
| `label` | `options[].label` |

| Field of `form` | Place in the contract |
| --- | --- |
| `version` | `form.version` |
| `type` | `form.type` |
| `reason` | `form.reason` |
| `reason_label` | `form.reason_label` |
| `options` | `form.tick` |
| `min` | `form.min` |
| `max` | `form.max` |
| `selected` | `form.ticked` |
| `questions` | `form.questions` |
| `cut` | `form.cut` |

| Field of a form's option | Place in the contract |
| --- | --- |
| `id` | `id` of the choice |
| `label` | `label` of the choice |
| `note` | `note` of the choice |

| Field of a form's question | Place in the contract |
| --- | --- |
| `id` | `form.questions[].id` |
| `prompt` | `form.questions[].prompt` |
| `note` | `form.questions[].note` |
| `required` | `form.questions[].required` |
| `mode` | `form.questions[].mode` |
| `options` | `form.questions[].options` |
| `other` | `form.questions[].other` |

| Field of `settled_cards` | Place in the contract |
| --- | --- |
| `id` | `record.id` |
| `answer` | `question.answer`. Without one, `question.status` is `moot` |
| `answered_by` | `question.answered_by` |
| `answered_at` | `question.answered_at`. Changed: a written time |

## A project's context

| Field of `contexts` | Place in the contract |
| --- | --- |
| `project_key` | `record.project` |
| `hub` | `record.context.page`. A project without a page has no record |
| `summary` | `record.context.summary` |
| `topics` | `record.context.topics` |

| Field of `topics` | Place in the contract |
| --- | --- |
| `name` | `topics[].name` |
| `path` | `topics[].page` |
| `line` | `topics[].line` |

## The list of switches

It is about a repo, not about a piece of work, and the contract has no kind of record for that.

| Field of `switches` | Place in the contract |
| --- | --- |
| `repos` | none yet |
| `reports` | none yet |

| Field of a report | Place in the contract |
| --- | --- |
| `repo` | none yet |
| `project` | none yet |
| `state` | none yet |
| `switches` | none yet |
| `broken` | none yet |
| `others_on` | none yet |
| `problem` | none yet |

| Field of a switch | Place in the contract |
| --- | --- |
| `key` | none yet |
| `on` | none yet |
| `name` | none yet |
| `what` | none yet |
| `kind` | none yet |
| `since` | none yet |
| `starts` | none yet |
| `waits_for` | none yet |
| `next` | none yet |
| `next_is` | none yet |
| `task` | none yet |
| `on_hold` | none yet |
| `test` | none yet |
| `cleanup` | none yet |
| `ended` | none yet |
| `careful` | none yet |
| `pull` | none yet |

| Field of `test` | Place in the contract |
| --- | --- |
| `share` | none yet |
| `of` | none yet |
| `start` | none yet |
| `result` | none yet |

| Field of `broken` | Place in the contract |
| --- | --- |
| `key` | none yet |
| `on` | none yet |

## The run report

It stays as it is.

| Field today | Place in the contract |
| --- | --- |
| `outcome` | `run.outcome` |
| `records` | `run.records` |
| `unchanged` | `run.unchanged` |
| `skipped` | `run.skipped` |
| `skipped_total` | `run.skipped_total` |
| `reason` | `run.reason` |
| `every_minutes` | `run.every_minutes` |
| `started_at` | `run.started_at`. New and optional, so no connector of today sends it |

## A message in the queue

What a runner reads today when it collects messages.

| Field today | Place in the contract |
| --- | --- |
| `id` | `command.id`. Changed: a text that is never used again |
| `runner` | dropped: the key says whose command it is |
| `kind` | `command.kind`. Changed: `comment` is now `note` |
| `target` | `command.record`, or `command.task` when the source has no record of it |
| `pr` | `command.about`. Changed: an address. **Fits badly** (7) |
| `pr_url` | dropped: `command.about` is the web address |
| `relay` | `command.relay_to`. **Fits badly** (7) |
| `task_key` | `command.task.key` |
| `task_summary` | `command.task.summary` |
| `task_criteria` | `command.task.done_when` |
| `about` | none. Only on an answer to a question in words, or what he wrote about one: its question and his words apart. `command.text` says both |
| `task_goal` | `command.task.goal` |
| `task_description` | `command.task.description` |
| `task_url` | `command.task.url` |
| `task_notes` | `command.task.notes` |
| `decision_code` | dropped: `command.record` is the question, and the connector knows its code |
| `text` | `command.text` |
| `created_by` | `command.from` |
| `created_at` | `command.at` |
| `delivered_at` | `delivered_command.delivered_at` |
| `delivered_evidence` | dropped: only the board shows it |
| `acted_at` | dropped: an acted command is not given out |
| `acted_evidence` | dropped: the same |
| `reply` | dropped: the same |
| `state` | dropped: the request says which commands it wants |
| `link` | `delivered_command.link` |
| `source_ref` | `delivered_command.ref` |
| `reply_by` | dropped: an acted command is not given out |
| `held_reason` | `command.unsure` for `unsure`. The other reasons are only shown on the board |
| `held_at` | dropped: only the board shows it |
| `not_sent_reason` | dropped: such a command is not given out |
| `not_sent_at` | dropped: the same |
| `project` | dropped: a connector on the gateway gives out only the commands of its own source |
| `on_board` | dropped: the gateway gives out no command for a record that the board stopped showing |
| `card_answer` | `command.answer`, field by field below |

| Field of `card_answer` | Place in the contract |
| --- | --- |
| `id` | `command.record`: the question is a record of its own |
| `version` | `answer.form_version` |
| `kind` | dropped, as on the card |
| `url` | dropped: the connector knows the page |
| `action` | `answer.action` |
| `options` | `answer.ticked` |
| `reason` | `answer.reason` |
| `answers` | `answer.questions`. Changed: `question` in it is now `id` |

## Saying what became of it

| Field today | Place in the contract |
| --- | --- |
| `state` | `command_report.status`. Changed: `held` is now `waiting` or `unsure` |
| `evidence` | `command_report.evidence` |
| `reply` | `command_report.reply` |
| `link` | `command_report.link` |
| `source_ref` | `command_report.ref` |
| `reply_by` | `command_report.reply_by` |
| `reason` | `command_report.reason`, below |
| `found` | dropped: the reason `already_answered` says it, and the question's own record brings the answer. **Fits badly** (8) |

| Reason today | Reason in the contract |
| --- | --- |
| `…_down`, with the source's name | `source_down` |
| `login_refused` | `login_refused` |
| `unsure` | the status `unsure` |
| `agent_busy` | `agent_busy` |
| `agent_retry` | `agent_busy` |
| `agent_paused` | `agent_paused` |
| `agent_off` | `agent_off` |
| `issue_paused` | `record_paused` |
| `issue_done` | `record_done` |
| `issue_canceled` | `record_canceled` |
| `not_on_board` | `record_not_found` |
| `review_format` | `text_not_allowed` |
| `too_old` | `too_old` |
| `refused` | `refused` |
| `issue_blocked` | `refused`; the evidence says that a message would change the record |
| `card_waits` | `refused`, the same |
| `no_agent` | `agent_off` |
| `switched_off` | dropped: the gateway gives a connector no command of a source that is off |
| `card_answered` | `already_answered` |
| `card_gone` | `question_gone` |
| `card_changed` | `question_changed` |

## What fits badly

**Leaving a field out now means something else.** Today an absent field mostly keeps what the board had. In the contract a
record is the full current state, so an absent field is cleared. This is behind most of the points below, and it is the first
thing to look at when a connector moves.

1. **`asked_codes`:** codes that an agent mentioned in a chat. It is a guess, so it counts only when the question was asked in
   that same chat. The link needs the extra field `in` for this one case.
2. **`own_chat`:** a chat becomes one more address of the item, which is simple. But an address belongs to one record, so the
   connector must still leave out a chat that two items share.
3. **`body`:** one connector reads each text only once and then stops sending it. Now it must send the text with every change
   of the record, or name `text` in `not_read` each time. The second way loses the text if the gateway ever forgets the record.
4. **`beat_at`:** a sign of life changes every few minutes, and each change is a whole record with its text. It is the largest
   part of what will be sent. The last sign of life must also be sent on after the agent stops.
5. **`cards`:** today the list on the item is the whole truth: a card that is not in it closes. As records of their own, cards
   that could not be read are named in the listing's `unread` and stay as they are, while the others can close.
6. **`standing`:** one record of a source is marked as the place for loose follow-ups. It is a filing rule of the board that
   travels in a record. It would be better as a setting of the source.
7. **`pr` and `relay`:** a merge goes to a connector that has no record of the change, and may have to be told to another
   agent too. The two addresses carry it, but only a connector that knows the other source can act on them.
8. **`found`:** today the answer found at the source arrives together with the report. Now it comes with the question's own
   record, at most one run later.
