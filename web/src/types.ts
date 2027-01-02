export type WaitingGroup = 'agent' | 'human' | 'source' | 'nobody'
export type ColumnId = 'backlog' | 'todo' | 'in_progress' | 'review' | 'done'

// One task behind the "needs you" label (flag blocked_needs_input): its question, the open PR waiting on you, or the
// ask of an item blocked on you (an Orca Needs-you item, a Kanban card), and where to answer it.
export interface NeedsInputAsk {
  task_key: string
  // `card`: a question card pending on its Paperclip issue; `assigned`: a Paperclip issue assigned to you.
  kind: 'question' | 'input' | 'pr' | 'card' | 'assigned'
  text: string
  source: string | null
  ref: string | null
  url: string | null
}

// An epic's next step as the Worker works it out from its tasks (issue #10): the oldest ask waiting on you, else the
// task in progress that moved last, else the waiting task that goes on first, else the first task to do. `title` is the task's goal, else its summary; `ask`
// is set for kind `ask` only (its text is null when the item asking has no words of its own).
export interface NextUp {
  kind: 'ask' | 'in_progress' | 'waiting' | 'todo'
  task_key: string
  title: string
  ask: { kind: NeedsInputAsk['kind']; text: string | null; url: string | null; ref: string | null; source: string | null } | null
  wait?: TaskWait // the task only waits (loopboard#133)
}

export interface Card {
  id: number
  key: string
  title: string
  goal: string | null
  project_key: string
  column: string
  stage: string | null
  progress: { done: number; total: number }
  owner: string | null
  waiting_on: string | null
  waiting_on_set?: string | null // the waiter set by hand, when the shown one differs
  waiting_since: number | null
  stalled: boolean
  flags: string[]
  review_owner: 'human' | 'agent' | null
  decisions_open?: number
  // Change type (docs/design-filing-format.md): not `type`. Absent from older servers.
  change_type?: string | null
  change_class?: 'initiative' | 'operational' | null
  change_type_source?: 'label' | 'commit_prefix' | 'ai' | 'manual' | null
  change_type_confidence?: number | null
  // The filing template parts it misses (GET /api/format rules).
  format_missing?: string[]
  // What only agents need to know: writing style, owner, an unsure type (loopboard#107).
  format_notes?: string[]
  // A collection of small fixes: it and its tasks need no design or plan. Absent on other epics.
  collection?: boolean
  // What its "needs you" label stands for; absent when nothing is asked.
  needs_input?: NeedsInputAsk[]
}

export interface ColumnData {
  column: string
  label: string
  count: number
  warn: boolean
  cards: Card[]
}

export interface BoardResponse {
  columns: ColumnData[]
}

export type AskKind = 'decide' | 'review' | 'release' | 'confirm' | 'later'

// What the human is asked and how to answer (docs/design-needs-you-questions.md).
export interface Ask {
  ask_kind: AskKind
  question: string | null
  answer_how: string | null
  reply_code: string | null
  auto: boolean
  missing_question: boolean
  // The ask's own decision view (task page): null when its reply code has no decision; absent from older servers.
  decision?: Decision | null
  // Where it is answered. On the task page only for a Paperclip issue assigned to you.
  url?: string | null
  // Asked in words, so the board takes the answer (loopboard#130); the others have a button, or are answered at their source.
  in_words?: true
  // The choices of an Orca item's question that has no code (loopboard#108).
  choices?: string[]
  // A stored question that waits for these open tasks (loopboard#105): it is `later` until they are done.
  waits_for?: WaitsFor[]
  // Its agent marked it as optional (loopboard#122): it is `later` and counts nowhere as waiting on you.
  optional?: true
  // A standard Confirm done only: what should be true, the agent's last words and the linked documents.
  proof?: {
    criteria: string[]
    check?: string | null // the one check at the end
    note: { text: string; at: number } | null
    links: { kind: string; title: string | null; ref: string }[]
  }
}

// Who gets what he writes about a question without a D-code: the agent responsible (null: nobody has the work), and the
// front-desk agent when it reads the message first.
export interface QuestionTo { agent: string | null; through: string | null }

// One answer to such a question (`answer`), or what he wrote without answering (`ask`), and where it stands.
export interface QuestionMessage extends QuestionTo {
  id: number
  kind: 'answer' | 'ask'
  question: string
  reply_code: string | null
  text: string
  created_at: number
  delivered_at: number | null
  acted_at: number | null
  reply: string | null
  reply_by: string | null
  state: 'queued' | 'delivered' | 'acted' | 'not_sent'
  not_sent_reason?: string
}

// GET /api/tasks/{key}/question, and the same of an epic.
export interface QuestionRead {
  question: string | null
  code: string | null
  answerable: boolean
  choices: string[]
  reason?: string // why the card behind it stopped, in its own words
  to: QuestionTo | null
  can_send: boolean
  why?: string
  messages: QuestionMessage[]
}

export interface WaitsFor { key: string; summary: string }

export interface ReleaseItem {
  ref: string
  title: string
  url: string | null
  project_key: string
  // Not counted: users will not notice it (`back_merge`, `docs`, `tests`, `docs_tests`; #119).
  why?: string
}

export interface AnswerAt {
  source: string
  ref: string
  url: string | null
  // `url` opens the question itself, so one button leads there.
  page?: boolean
  // A question of a source on the gateway: with a `card_form` it is answered here as well.
  gateway?: boolean
}

// The task a Needs you row's strip names: the card its decision is about, else the row's own task.
export type NeedsYouCard = { key: string; title: string } &
  Pick<TaskView, 'links_summary' | 'last_activity_at' | 'pr_counts' | 'agent_state' | 'wait'>

export interface NeedsYouRow extends Ask {
  kind: 'epic' | 'task' | 'release'
  id: number
  ref: string
  title: string
  project_key: string | null
  epic_key: string | null
  url: string | null
  waiting_on: string | null
  waiting_since: number | null
  reasons: string[]
  context: string | null
  items: ReleaseItem[] | null
  // The decision view of reply_code: `decision: Decision | null`, inline from Needs you (null when the code has
  // no decision). Optional here so older fixtures and bare-array servers still type-check.
  decision?: Decision | null
  // Task rows only; absent from older servers.
  card?: NeedsYouCard
  // How many more question cards wait on the same issue (loopboard#5); absent when this is the only one.
  more_questions?: number
}

// One page of /api/needs-you?limit=&offset=: `total` is every row, `to_answer` the rows not `later` (sidebar count).
export interface NeedsYouPage {
  rows: NeedsYouRow[]
  total: number
  to_answer: number
}

export interface StalledRow {
  kind: 'epic' | 'item' | 'task'
  id: number
  ref: string
  title: string
  epic_key?: string | null
  url?: string | null
  waiting_on: string | null
  waiting_group: WaitingGroup
  // Only an issue stands behind the task and nobody has started it (loopboard#64): the screen folds these.
  untouched?: boolean
  waiting_since: number | null
  stalled_for_hours: number
  source?: string
  external_id?: string
  // A task waiting on you with nothing to answer: listed at once, as "waiting on you, no question".
  no_question?: boolean
  // A task whose booked check is overdue (GitHub issue #7): when the check was due.
  check_due_at?: number
}

export interface UnfiledRow {
  id: number
  source: string
  external_id: string
  title: string
  url: string | null
  owner: string | null
  waiting_on: string | null
  last_activity_at: number
  project_key: string | null
  status_category: string
  category: string
  merged_at: number | null
  live_at: number | null
  // ['key'] for an open PR that names no key and closes no issue. Absent from older servers.
  format_missing?: string[]
}

// GET /api/filing-suggestions (docs/design-auto-filing.md, docs/design-filing-reader.md). What a suggestion or a filing
// points at: absent from older servers, where an item always went to a task and a task to an epic.
export type FilingTarget = 'task' | 'epic' | 'project' | 'note'

export interface ItemSuggestion {
  id: number
  item_id: number
  project_key: string | null
  target_type?: FilingTarget
  by_reader?: boolean
  target_key: string
  target_title: string
  target_epic_key: string | null
  score: number
  rank: number
  sure: boolean
  reasons: string[]
}

export interface TaskSuggestion {
  id: number
  task_key: string
  task_summary: string
  project_key: string
  target_type?: FilingTarget
  by_reader?: boolean
  target_key: string
  target_title: string
  score: number
  rank: number
  sure: boolean
  reasons: string[]
}

// What a question may be about: a task, else an epic or a project.
export interface QuestionSuggestion {
  id: number
  reply_code: string
  question: string
  status: DecisionStatus
  project_key: string | null
  target_type: FilingTarget
  by_reader?: boolean
  target_key: string
  target_title: string
  score: number
  rank: number
  sure: boolean
  reasons: string[]
}

export interface AutoFiling {
  id: number
  subject_type: 'item' | 'task' | 'decision'
  reply_code?: string | null
  by_hand?: boolean // a merge or a move a person made, kept for its Undo
  target_type?: FilingTarget
  by_reader?: boolean
  score: number
  reasons: string[]
  filed_at: number
  item_id: number | null
  title: string
  url: string | null
  task_key: string | null
  project_key: string
  target_key: string
  target_title: string
}

// An epic (or a project with its first epic) for work that fits none. Only the owner makes it.
export interface EpicProposal {
  id: number
  project_key: string
  project_name: string
  new_project: boolean
  title: string
  goal: string
  why: string
  members: { key: string; summary: string }[]
}

export interface FilingSuggestions {
  proposals: EpicProposal[]
  items: ItemSuggestion[]
  tasks: TaskSuggestion[]
  questions: QuestionSuggestion[]
  auto: AutoFiling[]
}

export interface Project {
  id: number
  key: string
  name: string
  created_at: number
}

export interface EpicEvent {
  id: number
  at: number
  actor: string
  via: string
  kind: string
  payload: Record<string, unknown> | null
}

export interface Relation {
  id: number
  kind: 'blocks'
  from_type: 'epic' | 'task' | 'item'
  from_id: number
  to_type: 'epic' | 'task' | 'item'
  to_id: number
}

export interface EpicDetailResponse {
  epic: Card & {
    next_step: string | null  // the hand-written line agents write; the page shows next_up instead
    next_up?: NextUp | null  // absent from older servers: no line then
    home_url?: string | null
    spec_url?: string | null
    plan_url?: string | null
    // Since when the epic is stalled (issue #40): set only while it reads as stalled; absent from older servers.
    stalled_since?: number | null
  }
  tasks: TaskView[]
  closed_tasks?: TaskView[]  // closed at the source without being done (#66): in no count; absent when there are none
  relations?: Relation[]
  events: EpicEvent[]
  decisions?: Decision[]
  // The epic's own question, only while it waits on him, and what he wrote about it (loopboard#130).
  ask?: Ask
  question_messages?: QuestionMessage[]
  docs?: DocLink[]  // the epic's own doc links
  // Events, decisions and runner lines, newest first, each with the task it is about (`task_key`) and `sync` on the
  // sync changes the page folds (issue #40); absent from older servers.
  activity?: ActivityRow[]
  // The newest row that says where the epic's work stands (the task page's Last rule); null when none.
  last?: ActivityRow | null
}

export type TaskStatus = 'todo' | 'in_progress' | 'waiting' | 'review' | 'done' | 'canceled'

// What a record is (docs/contract.md, Kinds). The Worker says it; no screen works it out from the source.
export type RecordKind = 'work' | 'run' | 'change' | 'request' | 'question' | 'follow_up' | 'context'

// `agent`: its source shows whether an agent works. `acts`: the task page asks what may be sent about it. `queue`: where
// messages to its agent wait.
export interface LinkSummary {
  source?: string // only when the key is not the source's name
  kind: RecordKind
  agent?: boolean
  acts?: boolean
  queue?: string
  count: number
  state: string  // the most advanced state of the source's links
  // Set when the links are in more than one state: each state with its count, open ones first (#7).
  states?: { state: string; count: number }[]
}

// A task as the Tasks board and epic detail show it.
export interface TaskView {
  id: number
  key: string
  type: 'task' | 'bug'
  summary: string
  description: string
  goal: string | null
  labels: string[]
  acceptance_criteria: string[]  // the done when outcomes (the name stays for API readers)
  end_check?: string | null  // one check at the end: the `Check:` last line of done_when
  done_when: string
  project_key: string
  epic_key: string | null
  status: TaskStatus
  flags: string[]
  reason: string
  priority: 'high' | 'medium' | 'low'
  owner: string | null
  waiting_on: string | null
  // Nobody has taken it (loopboard#64): only an untriaged issue stands behind it. `owner` and `waiting_on` are null.
  not_started?: boolean
  waiting_since: number | null
  stalled: boolean
  refs: string[]
  reporter: string
  links_summary: Record<string, LinkSummary>
  // The evidence rules the task fails at its stage, in rule order (docs/api.md, GET /api/evidence).
  evidence_missing?: string[]
  // Change type (docs/design-filing-format.md): not `type`. Absent from older servers.
  change_type?: string | null
  change_class?: 'initiative' | 'operational' | null
  change_type_source?: 'label' | 'commit_prefix' | 'ai' | 'manual' | null
  change_type_confidence?: number | null
  // The filing template parts it misses (GET /api/format rules).
  format_missing?: string[]
  // What only agents need to know: writing style, owner, an unsure type (loopboard#107).
  format_notes?: string[]
  // The standing task this per-revision task repeats (key), or null.
  likely_duplicate_of?: string | null
  last_activity_at: number
  decisions_open?: number
  needs_input?: NeedsInputAsk[]
  // Quiet board (docs/design-quiet-board.md). `in_backlog`: an open todo task the default views keep behind
  // "Backlog (n)" (no question for you, and no epic or no goal). `waits_on_you`: it has a question of its own on
  // Needs you; a stored human waiter without one is not "on you". Both absent from older servers.
  in_backlog?: boolean
  waits_on_you?: boolean
  // What the pull request it waits with needs before a merge, as a sentence, and the open tasks its question waits for
  // (loopboard#105); each absent without one.
  pr_need?: string
  waits_for?: WaitsFor[]
  // An open decision for the owner linked to the open task (GitHub issue #35): the newest one and how many are open.
  // It makes the task wait on him (`waits_on_you`) whatever its stored waiter; absent without one.
  decision_ask?: DecisionAsk
  // The task is only a question you may leave (loopboard#122).
  optional?: true
  // The heartbeat (design F § The heartbeat marker): present once a Kanban or Orca link of the task carries a beat
  // (connectors' `send_beat`); absent, the page keeps the links-only Running / Not running marker.
  agent_state?: AgentState
  // A scheduled wait (GitHub issue #7): present once an open link waits on its source and its connector reported
  // the wait (`send_wait`); absent, the card reads as before.
  wait?: TaskWait
  // A note in flight (GitHub issue #37): the open task's newest nudge its agent has not acted on, on the epic page
  // and the tasks board only; absent otherwise.
  note?: TaskNote
  // A review action in flight (loopboard#57): the open task's newest Merge, Close or Send back its agent has not acted
  // on, on the epic page and the tasks board only; absent otherwise.
  pending?: TaskPending
  // The epic read only (issue #40): when an open task of an open epic last made real progress, set when that is
  // longer ago than the status page's forgotten window; absent otherwise.
  no_progress_since?: number
  // Its linked work's facts (design F § The board card), each absent when it has none: its pull requests by state, the
  // link that moved last, and the running agent's own next step.
  pr_counts?: PrCounts
  last_change?: { at: number; text: string }
  next_hint?: string
}

// How many of a task's pull requests are in each state of its PR bar.
export type PrCounts = Record<'live' | 'merged' | 'you' | 'checks' | 'agent' | 'draft', number>

// `queued`: no runner has taken it (`at` when it was queued); `delivered`: `at` when it was delivered.
export interface TaskNote {
  state: 'queued' | 'delivered' | 'not_sent'
  runner: string
  at: number
}

// `at` is when the owner sent it; `queued`: no runner has taken it yet, `delivered`: the runner has it.
export interface TaskPending {
  kind: 'merge' | 'close' | 'send_back'
  state: 'queued' | 'delivered'
  runner: string
  at: number
  // The pull request it was sent about (`github:owner/repo#n`), from the queue (task page only); absent on rows.
  pr?: string | null
  // The open questions an agent asked after it about the same work (loopboard#57 part 2): on the task or its pull
  // request, oldest first. Absent with none. The epic page folds each one's own question task (`ask_task`) into
  // this row; the task page asks them in its Merge panel.
  follow_ups?: PendingFollowUp[]
}

export interface PendingFollowUp {
  code: string
  question: string
  asked_at: number
  ask_task: string | null
}

// What the task waits on and its next wake: `booked` (a future wake; `event` what can wake it sooner), `due` (just
// past), `overdue` (past the grace with nothing moved: the task is stalled) or `none` (nothing booked).
export interface TaskWait {
  what: string
  until: number | null
  event: string | null
  state: 'booked' | 'due' | 'overdue' | 'none'
  agent?: string // whose item waits, so who goes on then; absent when its source names none
}

export type AgentState =
  | { state: 'working'; agent: string | null; beat_at: number; note: string | null }
  | { state: 'quiet'; agent: string | null; beat_at: number | null }
  // `idle` (#27): the newest run waits at its prompt, so the note says idle, not stopped; absent when it ended.
  | { state: 'not_working'; agent: string | null; beat_at: number; idle?: boolean }

// One row of GET /api/format.
export interface FormatRow {
  kind: 'task' | 'epic' | 'pr'
  ref: string
  title: string
  project_key: string | null
  epic_key: string | null
  task_key: string | null
  owner: string | null
  url: string | null
  missing: string[]
  labels: string[]
  notes?: string[] // for agents: writing style, owner, an unsure type
  note_labels?: string[]
  created_at: number | null
}

export interface FormatResponse {
  counts: Record<FormatRow['kind'], number>
  note_counts?: Record<FormatRow['kind'], number>
  rows: FormatRow[]
}

// One evidence rule at the task's stage: ok with what satisfies it (`ref`; `from` for doc rules), or missing.
export interface EvidenceCheck {
  rule: string
  ok: boolean
  ref?: string
  from?: 'task' | 'epic'
}

export interface TaskEvidence {
  stage: 'backlog' | 'ready' | 'in_progress' | 'review'
  missing: string[]
  checks: EvidenceCheck[]
  exempt: { rule: string; why: string }[]
}

export interface DocLink {
  kind: 'note' | 'url'
  ref: string
  title: string
  role: string
  added_by: string
  added_at: number
}

// One row of GET /api/evidence.
export interface EvidenceRow {
  key: string
  summary: string
  project_key: string
  epic_key: string | null
  stage: TaskEvidence['stage']
  owner: string
  waiting_on: string | null
  missing: string[]
  labels: string[]
  since: number
}

export interface EvidenceResponse {
  counts: Record<TaskEvidence['stage'], number>
  rows: EvidenceRow[]
}

export type DecisionStatus = 'open' | 'answered' | 'picked_up' | 'done' | 'failed' | 'moot' | 'expired' | 'dropped'

export interface DecisionTrailEntry {
  at: number
  actor?: string
  kind: string
}

// A decision as the API shows it (read-only here).
export interface AskedInPlace {
  // The last four are the contract's, for a source on the gateway.
  kind: 'orca_chat' | 'orca_worker' | 'telegram' | 'job' | 'chat' | 'run' | 'topic'
  name: string | null
  // A Telegram topic's thread id (LOOPBOARD-181), linked with the Worker's telegram_topic_url.
  topic?: string | null
  url?: string // the place itself, when a source on the gateway gave its address
}

export interface CardOption { id: string; label: string; note?: string }

export interface CardQuestion {
  id: string
  prompt: string
  note?: string
  required: boolean
  mode: 'single' | 'multi' | 'text'
  options: CardOption[]
  other: boolean
}

// How a question card may be answered here (loopboard#73, docs/api.md): `confirm` its two buttons (`accept`, `reject`
// their labels), or `questions`. `not_sent`: his last answer to it, and why it did not go.
export interface CardForm {
  type: 'confirm' | 'questions'
  accept?: string
  reject?: string
  reason?: 'no' | 'optional' | 'required'
  reason_label?: string
  options?: CardOption[]
  min?: number
  max?: number
  selected?: string[]
  questions?: CardQuestion[]
  cut?: boolean
  not_sent?: AnswerBack
  // The id of the choice the asker recommends (a source on the gateway).
  pick?: string
}

// An answer that was not sent, and why; `evidence` is the connector's own line about it.
export interface AnswerBack { reason: string; at: number; text: string; evidence?: string }

export interface Decision {
  id: number
  reply_code: string
  question: string
  status: DecisionStatus
  // Only the single-decision read carries it: the value the answer route takes as expected_seq.
  seq?: number
  task_key: string | null
  project_key?: string | null
  // When the ask was made (the ask's real created time), seconds.
  asked_at?: number | null
  options: string[]
  pick: string | null
  target: string | null
  answer: string | null
  answered_by: string | null
  answered_via: 'loopboard' | 'telegram' | 'chat' | null
  answered_at: number | null
  // When the answer reached the agent that asked (the first decision.delivered event), null while it waits.
  // Absent from older servers.
  delivered_at?: number | null
  // When the router reported that the agent's ask had closed before the answer came (first decision.too_late).
  too_late_at?: number | null
  // Where a decision owned by its target (Kanban card, Paperclip issue, GitHub PR whose own connector sent it) is
  // answered; null when it is answered in Loopboard. A Loopboard answer reaches none of them.
  answer_at?: AnswerAt | null
  // Present only on an open question card that may be answered here (loopboard#73).
  card_form?: CardForm
  // A gateway source's open question whose last answer did not go, also when it can't be answered here now.
  not_sent?: AnswerBack
  // Where the answer of a decision answered in Loopboard is also posted afterwards (a Hermes ask's on_answer
  // target); null when none. Absent from older servers.
  answer_posted_to?: AnswerAt | null
  outcome_evidence: string | null
  // Why it is asked, what the options mean, where it came from (plain text or light Markdown); null when none.
  context?: string | null
  context_source?: string | null
  // True when the context was drafted afterwards from the chat message that asked.
  context_drafted?: boolean
  optional?: true
  // Where it was asked (an Orca chat or worker, a Telegram topic, a job), null when not known. Absent from older
  // servers.
  asked_in?: AskedInPlace | null
  // Why it is where it is, and whether that can be undone (only what no person linked). Absent from older servers.
  link?: { why: string; undo: boolean }
  epic_key?: string | null
  link_note?: string | null
  trail?: DecisionTrailEntry[]
  updated_at?: number
}

export interface TaskLane {
  epic: { key: string; title: string; progress: { done: number; total: number } } | null
  tasks: Record<string, TaskView[]>
}

export interface TasksBoardResponse {
  project: string
  columns: string[]
  lanes: TaskLane[]
}

export interface TaskLink {
  id: number
  ref: string
  source: string
  kind: RecordKind
  agent?: boolean
  acts?: boolean
  gateway?: true // it came through the gateway
  external_id: string
  title: string
  url: string | null
  status_category: string
  category: string
  owner: string | null
  waiting_on: string | null
  last_activity_at: number
  merged_at: number | null
  live_at: number | null
  // What a merged PR changes (#46): docs, tests or both have nothing to release. Absent from older servers.
  change_scope?: 'docs' | 'tests' | 'docs_tests' | 'code' | null
  // Whether an open PR can be merged now, or what it needs first (loopboard#105). Absent when never reported.
  merge_state?: 'ready' | 'draft' | 'conflict' | 'checks_failed' | 'checks_running' | 'changes_requested' | 'on_hold' | 'unknown'
  stalled: boolean
  format_missing?: string[]
  // The source's own words for what happens next (an agent's Orca or Kanban note); null when it has none.
  next_step?: string | null
}

// One row of a task's paged activity: an event (own fields) or a decision (its view), at `at`.
// What a task's activity row of a linked item or a runner message needs to say what happened.
export interface ActivityItem {
  kind?: RecordKind
  source: string
  title: string | null
  url: string | null
  external_id: string | null
}

export type ActivityRow =
  | ({
      type: 'event'
      subject_type?: string
      item?: ActivityItem
      // A nudge (`comment`) also carries its runner, when it was delivered and acted on, and the agent's reply.
      message?: { kind: string; text: string | null; runner?: string; delivered_at?: number | null; acted_at?: number | null
        reply?: string | null; link?: string | null; not_sent_reason?: string | null; held_reason?: string | null; source?: string
        about?: MessageAbout }
      // Set on a sync change only while the read shows them (`changes=all`), and always on the epic read.
      sync?: boolean
      // The epic read: the task the row is about (null for the epic's own rows).
      task_key?: string | null
    } & EpicEvent)
  | ({ type: 'decision'; at: number } & Decision)
  | (ProgressRow & { task_key?: string | null })

// One line a runner wrote on its own record (an Orca comment or report, a Kanban comment, result or block reason),
// shown as the runner wrote it (docs/design-task-page-f.md, Part A).
export interface ProgressRow {
  type: 'progress'
  id: number
  at: number
  item_id: number
  ref: string
  by: string
  kind: 'comment' | 'report' | 'result' | 'blocked'
  text: string
  source: string
  external_id: string
  item?: ActivityItem | null
}

// A task whose text followed its source and no longer does: a person's edit or the rewrite tool (issue #13).
export interface SourceStop {
  by: 'edit' | 'rewrite'
  at: number
  item: { source: string; kind?: RecordKind; external_id: string | null; title: string | null; url: string | null }
}

export interface TaskDetailResponse extends TaskView {
  // An open question's own task: the open task it is about, which its page opens instead (loopboard#108).
  work_key?: string
  no_epic?: boolean  // someone said it fits no epic; absent otherwise
  // Only on such a task.
  stopped_following_source?: SourceStop
  merged_into: string | null
  done_confirmed_at: number | null
  created_at: number
  updated_at: number
  links: TaskLink[]
  events: EpicEvent[]
  activity?: ActivityRow[]
  activity_total?: number
  // Sync changes (waiting_on flips, runner status changes, text changes at the source, filing clean-up, activity-time
  // bumps) the default activity leaves out.
  sync_hidden?: number
  // The brief's Last (issue #29): the newest row of the whole history that says where the work stands, null when no
  // row does. Absent from older servers.
  last?: ActivityRow | null
  question?: string | null
  answer_how?: string | null
  reply_code?: string | null
  ask_kind?: string | null
  not_before?: number | null
  epic_next_step?: string | null
  epic_next_up?: NextUp | null  // the epic's next step by the epic page's rule; null with none or no epic
  // The questions asked after his Merge, Close or Send back (its `pending.follow_ups`), each as its decision view.
  follow_ups?: (Decision & { ask_task: string | null })[]
  ask?: Ask | null
  // Every open decision of the task, oldest asked first, each as an ask with its decision view (and `seq`), so the
  // page answers them all at once (loopboard#58). Absent from older servers: the page then shows `ask` alone.
  open_asks?: Ask[]
  decisions?: Decision[]
  work_kind?: 'code' | 'other' | null
  docs?: DocLink[]
  epic_docs?: DocLink[]
  // null for a decision task and a done or canceled one.
  evidence?: TaskEvidence | null
  // What he answered or asked back about the task's questions without a D-code, newest first (loopboard#130).
  question_messages?: QuestionMessage[]
}

// The runner queue (docs/design-runner-queue.md): what the owner sent back to the agent that owns a task.
export type RunnerMessageKind = 'answer' | 'send_back' | 'revise' | 'cancel' | 'merge' | 'close' | 'validate' | 'comment'

export interface DecisionAsk {
  reply_code: string
  source?: string // only a question of a source on the gateway
  question: string
  asked_at: number
  open: number
}

// A message that answers a question in words, or asks back about one: its `text` holds all the agent needs, this only his words.
export interface MessageAbout { kind: 'answer' | 'ask'; question: string; text: string }

export interface RunnerMessage {
  about?: MessageAbout
  id: number
  runner: string // a queue of the board, or the source on the gateway
  source?: string // only a command handed to the gateway: the source it goes to
  command?: string
  evidence?: string | null
  kind: RunnerMessageKind
  target: string
  pr: string | null
  pr_url: string | null
  relay: string | null
  task_key: string | null
  task_summary: string | null
  decision_code: string | null
  text: string | null
  created_by: string
  created_at: number
  delivered_at: number | null
  delivered_evidence: string | null
  acted_at: number | null
  acted_evidence: string | null
  reply?: string | null  // the agent's reply, sent with its acted ack (a validation's per-criterion result)
  task_criteria?: string[]  // the task's done when outcomes and its `Check:` line, what a validation checks
  state: 'queued' | 'delivered' | 'acted' | 'not_sent'
  // A note to Paperclip only (loopboard#72): the comment it became, who replied, why it waits or was not sent.
  link?: string | null
  source_ref?: string | null
  reply_by?: string | null
  held_reason?: string | null
  held_at?: number | null
  not_sent_reason?: string | null
  not_sent_at?: number | null
}

// Where a note on a Paperclip task goes. `agent` is the one the issue is assigned to (null: a note starts nobody);
// `closed` says the issue is done or canceled, so none is sent.
export interface NoteRoute {
  runner: 'paperclip'
  target: string
  ref: string
  url: string | null
  agent: string | null
  closed: 'issue_done' | 'issue_canceled' | null
}

export interface TaskMessagesResponse {
  runner: string | null // a queue of the board, or a source on the gateway
  target: string | null
  tracked_only: boolean
  source_url: string | null
  // Whose work it is, when tracked only.
  source?: string
  // Work of a gateway source: the commands it said it accepts, in the contract's words. No other can be sent.
  declared?: string[]
  // An open PR on a task waiting on the owner: Merge, Send back and Close go to `runner`.
  review: TaskReview | null
  can_send: boolean
  messages: RunnerMessage[]
  // The bump box (issue #30), only while BUMP_AGENTS is on: a task with no runner record that goes to Hermes as
  // itself (`unlinked`, target `task:<KEY>`), or one whose agent no runner reaches (`no_runner`) and why;
  // `no_agent` (issue #36): a task waiting for his Confirm done that names no agent at all.
  unlinked?: boolean
  no_runner?: 'paperclip' | 'unknown' | 'no_agent'
  agent?: string | null
  // Where the work stands at its source (Paperclip issue, else GitHub PR or issue), from the board's own record.
  source_status?: SourceStatus | null
  // Present only on a Paperclip task whose project PAPERCLIP_NOTES names (loopboard#72): it takes a note.
  note?: NoteRoute
}

export interface SourceStatus {
  source: string
  ref: string
  url: string | null
  status: string
  category: string
  synced_at: number | null
}

export interface TaskReview {
  pr: string
  url: string | null
  runner: string
  target: string
  relay: string | null
  declared?: string[] // it goes to a source on the gateway, which takes only these
}

// GET /api/projects/{key}/status (docs/design-task-page-f.md, Part B).
export interface StatusEpic { key: string; title: string }

export interface StatusHeadline {
  moving: number; waiting?: number
  waits_on_you: number
  forgotten: number
  // The epic with the most forgotten tasks; key and title null for the tasks with no epic.
  top_epic: { key: string | null; title: string | null; count: number } | null
}

export interface StatusNeed {
  key: string
  kind: 'you' | 'nothing_running'
  text: string
  summary: string
  epic: StatusEpic | null
  at: number
  button: 'Review' | 'Answer' | 'Open'
  url: string | null
}

export interface StatusUpdate { key: string; text: string; at: number; by: string | null }

export interface StatusWaiting { key: string; summary: string; epic: StatusEpic | null; wait: TaskWait }

export interface StatusForgotten {
  epic: StatusEpic | null
  count: number
  oldest_at: number
  tasks: { key: string; summary: string; last_at: number }[]
}

// A project's read-only context from its wiki hub (GET /api/projects/{key}/context, issue #42). Note paths are
// relative to the wiki folder, the form of a note doc link; null when there is no page.
export interface ContextTopic { name: string; path: string | null; line: string | null }
export interface ProjectContext {
  hub: string | null
  summary: string | null
  topics: ContextTopic[]
  source: string
  synced_at: number
}
export interface ProjectContextResponse { project: { key: string; name: string }; context: ProjectContext | null }

export interface ProjectStatusResponse {
  project: { key: string; name: string }
  forget_days: number
  headline: StatusHeadline
  needs: StatusNeed[]
  update: StatusUpdate[]
  more_moved: number
  forgotten: StatusForgotten[]
  not_started: { key: string; summary: string }[]
  release: number
  parked_epics: number
  // What only waits, the next to go on first (loopboard#134). Absent from older servers.
  waiting?: StatusWaiting[]
  // What is not live of the project's own repos (#119). Absent from older servers.
  not_live?: { waiting: number; in_release: number; open: number; since: number | null }
}

// GET /api/not-live (#119): what is not on the live branch yet, per project whose repo is released.
export interface NotLivePull {
  ref: string
  number: string
  title: string
  url: string | null
  state: 'merged' | 'draft' | 'checks' | 'ready' | 'on_hold' | 'needs_work' | 'unread'
  need?: string
  why?: string
  at: number // merged, or opened
  base: string | null
  task: { key: string; title: string; project_key: string } | null
}
export interface NotLiveRelease extends NotLivePull { merged: NotLivePull[] }
export interface NotLiveRepo { repo: string; releases: NotLiveRelease[]; merged: NotLivePull[]; open: NotLivePull[]; apart: NotLivePull[] }
export interface NotLiveProject {
  key: string
  name: string
  waiting: number
  in_release: number
  open: number
  apart: number
  elsewhere: number
  since: number | null
  open_since: number | null
  repos?: NotLiveRepo[]
  switches?: Switches | null // absent: no repo sends a list; null: none of this project's repos has one
}

// The switches of a project (loopboard#136). A date without a time has `day`; `at` is then the start of that day in WIB.
export interface SwitchDate { at: number; day?: boolean }
export type SwitchGroup = 'stopped' | 'off' | 'testing' | 'starts' | 'cleanup'
export interface SwitchBrief { id: string; name: string; at: SwitchDate; next_is: string | null }
export interface SwitchRow {
  id: string
  key: string // the setting: only in the details and in what is copied
  repo: string
  group: SwitchGroup
  name: string
  what: string
  on: boolean
  kind: 'feature' | 'test' | 'pause'
  since: SwitchDate | null
  next: SwitchDate | null
  due: SwitchDate | null
  due_is: 'next' | 'result' | 'starts' | null
  test: { share: number; of: string; start: SwitchDate | null; result: SwitchDate | null } | null
  ended: SwitchDate | null
  task: { key: string; title: string | null; status: string | null; project_key: string | null } | null
  late: boolean
  forgotten: boolean
  task_closed: boolean
  yours: boolean
  waits_for?: string
  next_is?: string
  on_hold?: boolean
  cleanup?: string
  careful?: string
  pull?: number
  kept_at?: number
}
export interface SwitchListState { repo: string; state: 'read' | 'none' | 'failed'; read_at: number | null; reported_at: number; problem: string | null; silent: boolean }
export interface Switches extends Record<SwitchGroup, number> {
  on: number
  others_on: number
  red: Record<SwitchGroup, number>
  forgotten: number
  careful: number
  result: SwitchDate | null
  starts_at: SwitchDate | null
  stopped_since: SwitchDate | null
  yours: SwitchBrief | null
  overdue: SwitchBrief[]
  lists: SwitchListState[]
  rows?: SwitchRow[]
}
export interface NotLiveResponse { projects: NotLiveProject[]; waiting: number; tracked: boolean }

// GET /api/projects/{key}/epics (navigation D2, issue #41): every epic of one project.
export interface ProjectEpic {
  key: string
  title: string
  column: string
  stage: string | null
  progress: { done: number; total: number }
  on_you: number
  stalled: boolean
}
export interface ProjectEpicsResponse {
  project: { key: string; name: string }
  open: number
  epics: ProjectEpic[]
}

// GET /api/sources: how each source's runs go. A source that never reported has only `name` and `state: 'unknown'`.
// GET /api/ingest/gateway (docs/api.md): what waits at the gateway for a person or an agent.
export interface SetAside {
  id: string
  record: string | null
  type: string | null
  title: string | null
  url?: string // its page, when the board has the record
  reason: string
  by: 'gateway' | 'board'
  at: number
}
export interface GatewaySource {
  name: string
  label: string
  every_minutes: number
  switched_on: boolean
  waiting: number
  waiting_since: number | null
  set_aside_total: number
  set_aside: SetAside[]
  held?: { code: string; at: number; records: number; open_records: number; ids: string[] }
}
export interface GatewayOverview {
  connected: boolean
  answers?: boolean
  sources: GatewaySource[]
}

export type SourceState = 'good' | 'partly_good' | 'quiet' | 'off' | 'unknown'
export interface Source {
  name: string
  route?: 'gateway' | 'direct' // how it reports; absent from older servers
  // It sends a project's notes and no work.
  notes_only?: boolean
  state: SourceState
  last_heard_at?: number
  last_good_at?: number | null
  last_run?: 'good' | 'partly_good' | 'failed' | 'off'
  reason?: string | null
  records?: number | null
  skipped_total?: number
  skipped?: { id: string; reason: string; url?: string }[]
  every_minutes?: number | null
}
