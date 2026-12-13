// Words and limits of the runner queue panel (components/RunnerQueue.tsx).
import type { RunnerMessage, RunnerMessageKind } from './types'

// The sources whose tasks have a runner (or, Paperclip, are tracked only): only those tasks load the queue.
export const QUEUE_SOURCES = new Set(['kanban', 'orca', 'hermes-asks', 'paperclip'])
export const TEXT_MAX = 500

export type SendKind = Exclude<RunnerMessageKind, 'answer'>

export const QUEUE = {
  heading: 'Back to the agent',
  runner: { hermes: 'Hermes', orca: 'Orca' } as Record<string, string>,
  kind: { answer: 'Answer', send_back: 'Send back', revise: 'Ask for revision', cancel: 'Cancel' } as Record<RunnerMessageKind, string>,
  textLabel: { send_back: 'What is wrong?', revise: 'What should change?', cancel: 'Why cancel? (optional)' } as Record<SendKind, string>,
  send: { send_back: 'Send it back', revise: 'Send revision request', cancel: 'Send cancel' } as Record<SendKind, string>,
  goesTo: (runner: string, target: string) =>
    `Goes to ${QUEUE.runner[runner] ?? runner} (${target}). The agent reopens its own record when it acts.`,
  tracked: 'Tracked only: Paperclip runs this work, so nothing is sent from here.',
  answerAt: 'Answer at its source ↗',
  noMessages: 'Nothing sent back yet.',
  state: { queued: 'Queued', delivered: 'Delivered', acted: 'Acted on' } as Record<RunnerMessage['state'], string>,
  failed: 'Could not send it. Try again.',
  refused: { tracked_only: 'This task is tracked only; answer it at its source.', no_runner: 'No agent owns this task.',
    merged: 'This task was merged into another one.' } as Record<string, string>,
  forbidden: 'Only you can send work back.',
}
