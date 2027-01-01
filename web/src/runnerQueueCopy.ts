// Words and limits of the runner queue panel (components/RunnerQueue.tsx).
import { siteName } from './sourceWords'
import type { RunnerMessage, RunnerMessageKind, TaskReview } from './types'

export const TEXT_MAX = 500

export type SendKind = Exclude<RunnerMessageKind, 'answer'>

export const QUEUE = {
  heading: 'Back to the agent',
  runner: { hermes: 'Hermes', orca: 'Orca', paperclip: 'Paperclip' } as Record<string, string>,
  kind: { answer: 'Answer', send_back: 'Send back', revise: 'Ask for revision', cancel: 'Cancel', merge: 'Merge',
    close: 'Close', validate: 'Ask to validate', comment: 'Nudge' } as Record<RunnerMessageKind, string>,
  textLabel: { send_back: 'What is wrong?', revise: 'What should change?', cancel: 'Why cancel? (optional)',
    merge: 'Note for the agent (optional)', close: 'Why close it? (optional)',
    validate: 'Anything to check in particular? (optional)', comment: 'Your note to the agent' } as Record<SendKind, string>,
  send: { send_back: 'Send it back', revise: 'Send revision request', cancel: 'Send cancel',
    merge: 'Ask the agent to merge', close: 'Ask the agent to close', validate: 'Ask the agent to validate',
    comment: 'Send' } as Record<SendKind, string>,
  validateHint: 'The agent checks each done-when outcome and the one check at the end (met, not met or can\u2019t tell, with evidence) and replies here.',
  replyHeading: 'Agent\u2019s reply',
  // The panel of one that did not go, or still waits: `Your nudge to Orca`.
  sentTo: (kind: RunnerMessageKind, place: string) => `${{ comment: 'Your nudge', validate: 'Your request to validate', send_back: 'Your Send back',
    revise: 'Your request for a revision', cancel: 'Your Cancel', merge: 'Your Merge', close: 'Your Close', answer: 'Your answer' }[kind]} to ${place}`,
  again: 'Send again',
  prName: (pr: string) => pr.replace(/^[\w-]+:/, ''),
  reviewLink: (pr: string) => `Review PR ${QUEUE.prName(pr)} ↗`,
  // Where the PR actions go, in plain words: no record ids (loopboard#55).
  goesTo: (runner: string) => `Goes to ${toolName(runner)}. The agent reopens its own record when it acts.`,
  // The review's question as the actions panel heads it when no question card asks it in words.
  mergeAsk: (pr: string) => `Merge PR ${QUEUE.prName(pr)}?`,
  reviewGoesTo: (r: TaskReview, agent?: string) => r.relay
    ? 'Merge, Send back and Close go to Hermes, which passes them on to the Paperclip issue. Loopboard never merges.'
    : `Merge, Send back and Close go to ${agent && agent !== NOBODY && agent !== toolName(r.runner) ? `${agent} through ` : ''}${toolName(r.runner)}. Loopboard never merges.`,
  tracked: 'Tracked only: Paperclip runs this work, so nothing is sent from here.',
  answerAt: 'Answer at its source ↗',
  noMessages: 'Nothing sent back yet.',
  state: { queued: 'Queued', delivered: 'Delivered', acted: 'Acted on', not_sent: 'Not sent' } as Record<RunnerMessage['state'], string>,
  failed: 'Could not send it. Try again.',
  refused: { tracked_only: 'This task is tracked only; answer it at its source.', no_runner: 'No agent owns this task.',
    merged: 'This task was merged into another one.', no_review: 'No open PR waits on you here.',
    issue_done: 'The Paperclip issue is done, so no note was sent.',
    issue_canceled: 'The Paperclip issue is canceled, so no note was sent.',
    no_agent: 'No agent has the Paperclip issue, so nobody would answer. Nothing was sent.',
    validate_waits: 'You asked already and the answer is not in yet. Nothing more was sent.',
    nudge_off: 'Nudges are not switched on yet.',
    switched_off: 'The tool that does this work is switched off in Loopboard, so nothing was sent. Your text is kept here.',
    not_accepted: 'The tool that does this work does not take this from here, so nothing was sent.' } as Record<string, string>,
  // Nobody knows whether it was kept: the same words sent again are the same message, so it never arrives twice.
  noAnswer: 'Loopboard can\u2019t reach the service that sends messages, so it may not be saved. Your text is kept here: send it again in a minute.',
  forbidden: 'Only you can send work back.',
}

// Who carries a message, by name: a queue of the board, or a source on the gateway.
export const toolName = (runner: string): string => QUEUE.runner[runner] ?? siteName(runner)

// Why a send was refused (its status and body), or `fallback`.
export function refusal(status: number, body: unknown, fallback: string = QUEUE.failed): string {
  if (status === 403) return QUEUE.forbidden
  const why = (body as { detail?: string } | null)?.detail ?? ''
  if (status === 503 && why === 'no_answer') return QUEUE.noAnswer
  return status === 409 ? QUEUE.refused[why] ?? fallback : fallback
}

// The nudge box (design F § The nudge, plan slice 3): pinned copy.
export const NUDGE = {
  heading: (agent: string) => `Nudge ${agent}`,
  placeholder: 'Ask for a change, add context\u2026',
  placeholderOne: (agent: string) => `Nudge ${agent}\u2026`,
  send: 'Send',
  working: (agent: string) => `${agent} is working: it reads this on its next step. Shows Delivered, then Acted.`,
  goesTo: (runner: string) => `Goes to ${runner}. Shows Delivered, then Acted.`,
  notWorking: (agent: string) => `No agent is working: a nudge reopens ${agent}\u2019s record.`,
  off: QUEUE.refused.nudge_off,
  // The bump box (issue #30): a task with no agent record, a stalled one, and an agent no runner reaches.
  // Its note goes to whoever takes notes on unowned work, which differs by setup (issue #77): no name and no card.
  unlinked: 'An agent finds who has this work, or starts it, and replies here. Shows Delivered, then Acted.',
  unlinkedRunner: 'an agent',
  continueNote: 'Carry on with this task. If something blocks you, tell me what you need.',
  continue: 'Continue',
  queuedFor: (runner: string) => `Queued, waiting for ${runner}`,
  tracked: (agent: string, place: string) => `${agent} works in ${place}, which Loopboard only tracks.`,
  atSource: 'Nudge it at its source ↗',
  unknown: (agent: string) => `Loopboard can\u2019t reach ${agent} yet: no runner takes its notes.`,
  sourceStatus: (where: string, status: string, ago: string | null) =>
    `${where}: ${status}.${ago ? ` Last change synced ${ago}.` : ''}`,
  noSource: 'No Paperclip issue, GitHub issue or PR is linked.',
  // A task waiting for his Confirm done (issue #36): the box takes what is missing; the confirm card's line says where
  // the note goes, or where to tell the agent when no runner carries one.
  placeholderMissing: (agent: string) => `Tell ${agent} what is missing\u2026`,
  confirmHere: (agent: string) => `Press Confirm done, or tell ${agent} what is missing in the box below.`,
  confirmAt: (agent: string, where: string) => `Press Confirm done, or tell ${agent} what is missing on its ${where}.`,
  confirmIn: (agent: string, place: string) => `Press Confirm done, or tell ${agent} what is missing in ${place}.`,
  confirmElsewhere: (agent: string) => `Press Confirm done, or tell ${agent} what is missing where it runs: Loopboard can\u2019t send it a note.`,
  // One that names no agent (R2 a): the box shows disabled with why, and the line promises no note.
  noAgent: 'No agent is named on this task, so there is no one to send a note to.',
  noAgentPlaceholder: 'No agent to send a note to',
  confirmNoAgent: 'Press Confirm done if the work is finished. No agent is named on this task.',
  // The Needs you row of such a task leads to the task page, where the box is.
  confirmRow: 'Tell the agent what is missing',
}

// The task page's actions panel (loopboard#55, design A3): a main action, a second one and More; every other action
// under More, Cancel task apart at its right end. Reasons are plain words, never a record id.
export const NOBODY = 'the agent'
export const ACTIONS = {
  heading: (agent: string) => (agent && agent !== NOBODY ? `Send to ${agent}` : 'Agent actions'),
  waiting: 'Waiting on you',
  // An agent's question after his Merge, Close or Send back (loopboard#57 part 2, design A): the panel asks it.
  followUp: (about: string, codes: string[], at: string) => ['Waiting on you', about, codes.join(', '), at].join(' · '),
  // Answering one of its options (one tap opens this, Send answer sends it).
  followUpAsk: (code: string, option: string, agent: string) => `Answer ${code} with “${option}”? ${agent} gets it on its next turn.`,
  followUpOff: (code: string) => `Answering here is switched off: reply ${code} in the chat that asked it.`,
  followUpAt: 'Answer it at',
  more: 'More', less: 'Less',
  label: { nudge: 'Nudge', validate: 'Ask to validate', send_back: 'Send back', revise: 'Ask for revision', merge: 'Merge',
    close: 'Close', confirm: 'Confirm done', confirm_linked: 'Confirm done', move: 'Move', cancel: 'Cancel task' } as Record<string, string>,
  noAgent: 'No agent is named on this task, so there is no one to send it to.',
  own: 'Actions on this task',
  // Linked work nobody has started (loopboard#129), in place of a main button; `asked`: a question waits on him above.
  untaken: (asked: boolean) => `${asked ? 'Only your answer is needed now. ' : ''}No agent has taken this task yet, so there is nothing to validate.`,
  closed: 'This task is closed, so there is nothing to send its agent.',
  unlinked: 'Ask to validate works once an agent\u2019s work is linked to this task. Until then, send a nudge.',
  validateQueued: (agent: string) => `Asked to validate. Waiting for ${agent} to pick it up.`,
  linkedConfirm: 'Links stop moving this task once you confirm it.',
  keepOpen: 'Keep it open',
  confirmYes: (key: string) => `Yes, ${key} is done`,
  // One Cancel task: it asks once more, then tells the agent (when one takes it) and sets the status.
  cancelAsk: (agent: string | null) => agent ? `${agent} is told to stop, then the task is canceled.` : 'The task is canceled.',
  cancelYes: (key: string) => `Yes, cancel ${key}`,
  keep: 'Keep it',
  cancelNotTold: (agent: string) => `Could not tell ${agent} to stop, so the task was not canceled. Try again.`,
  cancelHalf: (agent: string) => `${agent} was told to stop, but the task's status did not change. Press Cancel task again to set it.`,
  cancelFailed: 'Cancel failed.',
  noteOptional: 'Note for the agent (optional)',
}

// A note on a task with no agent record is sent to the task itself (`task:<KEY>`), not to one runner's card or item.
export const toTaskItself = (target: unknown): boolean => typeof target === 'string' && target.startsWith('task:')
export const UNLINKED_GOES = 'Goes to an agent that finds who has this work, or starts it'
