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
  validateHint: 'The agent checks each acceptance criterion (met, not met or can\u2019t tell, with evidence) and replies here.',
  replyHeading: 'Agent\u2019s reply',
  prName: (pr: string) => pr.replace(/^github:/, ''),
  reviewLink: (pr: string) => `Review PR ${QUEUE.prName(pr)} ↗`,
  reviewGoesTo: (r: TaskReview) => r.relay
    ? `Merge, Send back and Close go to Hermes, which relays them to ${r.relay.replace(/^paperclip:/, 'Paperclip issue ')}. Loopboard never merges.`
    : `Merge, Send back and Close go to ${QUEUE.runner[r.runner] ?? r.runner} (${r.target}). Loopboard never merges.`,
  goesTo: (runner: string, target: string) =>
    `Goes to ${QUEUE.runner[runner] ?? runner} (${target}). The agent reopens its own record when it acts.`,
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
  goesTo: (runner: string, target: string) => `Goes to ${runner} (${target}). Shows Delivered, then Acted.`,
  notWorking: (agent: string) => `No agent is working: a nudge reopens ${agent}\u2019s record.`,
  off: QUEUE.refused.nudge_off,
}
