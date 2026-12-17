// Words and limits of the runner queue panel (components/RunnerQueue.tsx).
import type { RunnerMessage, RunnerMessageKind, TaskReview } from './types'

// The sources whose tasks have a runner (or, Paperclip, are tracked only): only those tasks load the queue.
// A GitHub PR counts too: an open PR waiting on the owner gets review actions.
export const QUEUE_SOURCES = new Set(['kanban', 'orca', 'hermes-asks', 'paperclip', 'github'])
export const TEXT_MAX = 500

export type SendKind = Exclude<RunnerMessageKind, 'answer'>

export const QUEUE = {
  heading: 'Back to the agent',
  runner: { hermes: 'Hermes', orca: 'Orca' } as Record<string, string>,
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
  prName: (pr: string) => pr.replace(/^github:/, ''),
  reviewLink: (pr: string) => `Review PR ${QUEUE.prName(pr)} ↗`,
  reviewGoesTo: (r: TaskReview) => r.relay
    ? `Merge, Send back and Close go to Hermes, which relays them to ${r.relay.replace(/^paperclip:/, 'Paperclip issue ')}. Loopboard never merges.`
    : `Merge, Send back and Close go to ${QUEUE.runner[r.runner] ?? r.runner} (${r.target}). Loopboard never merges.`,
  goesTo: (runner: string, target: string) =>
    `Goes to ${QUEUE.runner[runner] ?? runner} (${targetName(target)}). The agent reopens its own record when it acts.`,
  tracked: 'Tracked only: Paperclip runs this work, so nothing is sent from here.',
  answerAt: 'Answer at its source ↗',
  noMessages: 'Nothing sent back yet.',
  state: { queued: 'Queued', delivered: 'Delivered', acted: 'Acted on' } as Record<RunnerMessage['state'], string>,
  failed: 'Could not send it. Try again.',
  refused: { tracked_only: 'This task is tracked only; answer it at its source.', no_runner: 'No agent owns this task.',
    merged: 'This task was merged into another one.', no_review: 'No open PR waits on you here.',
    nudge_off: 'Nudges are not switched on yet.' } as Record<string, string>,
  forbidden: 'Only you can send work back.',
}

// The nudge box (design F § The nudge, plan slice 3): pinned copy.
export const NUDGE = {
  heading: (agent: string) => `Nudge ${agent}`,
  placeholder: 'Ask for a change, add context\u2026',
  placeholderOne: (agent: string) => `Nudge ${agent}\u2026`,
  send: 'Send',
  working: (agent: string) => `${agent} is working: it reads this on its next step. Shows Delivered, then Acted.`,
  goesTo: (runner: string, target: string) => `Goes to ${runner} (${targetName(target)}). Shows Delivered, then Acted.`,
  notWorking: (agent: string) => `No agent is working: a nudge reopens ${agent}\u2019s record.`,
  off: QUEUE.refused.nudge_off,
  // The bump box (issue #30): a task with no agent record, a stalled one, and an agent no runner reaches.
  noCard: (runner: string) => `No card yet: ${runner} opens one for this task when it reads this. Shows Delivered, then Acted.`,
  continueNote: 'Carry on with this task. If something blocks you, tell me what you need.',
  continue: 'Continue',
  queuedFor: (runner: string) => `Queued, waiting for ${runner}`,
  paperclip: (agent: string) => `${agent} works in Paperclip, which Loopboard only tracks.`,
  atSource: 'Nudge it at its source ↗',
  unknown: (agent: string) => `Loopboard can\u2019t reach ${agent} yet: no runner takes its notes.`,
  source: { paperclip: 'Paperclip issue', github: 'GitHub PR', 'github-issues': 'GitHub issue' } as Record<string, string>,
  sourceStatus: (where: string, status: string, ago: string | null) =>
    `${where}: ${status}.${ago ? ` Last change synced ${ago}.` : ''}`,
  noSource: 'No Paperclip issue, GitHub issue or PR is linked.',
  // A task waiting for his Confirm done (issue #36): the box takes what is missing; the confirm card's line says where
  // the note goes, or where to tell the agent when no runner carries one.
  placeholderMissing: (agent: string) => `Tell ${agent} what is missing\u2026`,
  confirmHere: (agent: string) => `Press Confirm done, or tell ${agent} what is missing in the box below.`,
  confirmAt: (agent: string, where: string) => `Press Confirm done, or tell ${agent} what is missing on its ${where}.`,
  confirmInPaperclip: (agent: string) => `Press Confirm done, or tell ${agent} what is missing in Paperclip.`,
  confirmElsewhere: (agent: string) => `Press Confirm done, or tell ${agent} what is missing where it runs: Loopboard can\u2019t send it a note.`,
  // One that names no agent (R2 a): the box shows disabled with why, and the line promises no note.
  noAgent: 'No agent is named on this task, so there is no one to send a note to.',
  noAgentPlaceholder: 'No agent to send a note to',
  confirmNoAgent: 'Press Confirm done if the work is finished. No agent is named on this task.',
  // The Needs you row of such a task leads to the task page, where the box is.
  confirmRow: 'Tell the agent what is missing',
}

// A runner-queue target as the page names it: a task with no agent record (`task:<KEY>`) is a card Hermes opens.
export const NEW_CARD = 'new card'
export function targetName(target: string): string {
  return target.startsWith('task:') ? NEW_CARD : target
}
