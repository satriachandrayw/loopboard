// The nudge's rules (design F § The nudge, plan slice 3): a short note from the task page to the agent that owns
// the task, queued as a runner-queue `comment`. Components/NudgeBox.tsx renders it; activityRow.ts words its rows.
// The bump box (issue #30) extends it to every open task that waits on an agent, with or without an agent record.
import { personName } from './activity'
import type { Marker } from './brief'
import { newestNote, paperHint } from './paperNote'
import { NUDGE, QUEUE } from './runnerQueueCopy'
import type { ActivityRow, TaskLink, TaskMessagesResponse } from './types'

// The agent the task's links name (`agent:bot` -> Bot), else undefined.
export const agentName = (marker: Marker | null): string | undefined =>
  marker?.agent ? personName(`agent:${marker.agent}`) : undefined

// Who the nudge reaches, as a name: the agent the task's links name, else the agent the task waits on (the bump
// read's `agent`), else its runner (Orca, Hermes).
export function nudgeAgent(marker: Marker | null, q: Pick<TaskMessagesResponse, 'runner' | 'agent'> | null): string {
  return agentName(marker) ?? (q?.agent ? personName(`agent:${q.agent}`) : undefined)
    ?? ((q?.runner && (QUEUE.runner[q.runner] ?? q.runner)) || 'the agent')
}

const AGENT_SOURCES = new Set(['orca', 'kanban'])
const CLOSED = new Set(['done', 'canceled'])
const runnerName = (runner: string) => QUEUE.runner[runner] ?? runner

// The line under the box: the agent is working; every agent record is closed, so the runner reopens one (state c);
// no record at all, so Hermes opens a card (the bump box); else where it goes (an agent stopped to wait for the owner
// keeps its record open: state a).
export function nudgeHint(marker: Marker | null, q: Pick<TaskMessagesResponse, 'runner' | 'target' | 'unlinked' | 'note' | 'messages'>,
  agent: string, links: Pick<TaskLink, 'source' | 'category'>[]): string {
  if (q.note) return paperHint(q.note, newestNote(q))
  if (q.unlinked && q.runner) return NUDGE.noCard(runnerName(q.runner))
  // A quiet run (heartbeat: open but silent for over an hour) is not claimed as working: the hint says where it goes.
  if (marker?.state === 'running' || marker?.state === 'working') return NUDGE.working(agent)
  const open = links.some((l) => AGENT_SOURCES.has(l.source) && !CLOSED.has(l.category))
  if ((marker?.state === 'not_running' || marker?.state === 'not_working') && !open) return NUDGE.notWorking(agent)
  return NUDGE.goesTo(q.runner ? runnerName(q.runner) : agent)
}

// The box shows while the switch is on, for a session that may send, on a task an agent owns. A task tracked only
// (Paperclip), or (bump box) one whose agent no runner reaches, shows it disabled with why and where its work
// stands; with no runner and no reason at all there is nothing to act on, so no box.
export const nudgeShown = (on: boolean, q: TaskMessagesResponse | null): q is TaskMessagesResponse =>
  on && !!q && q.can_send && (!!q.runner || q.tracked_only || !!q.no_runner)

// The box is disabled: nothing would carry a note (a Paperclip issue takes one while `note` is there and it is open).
export const nudgeClosed = (q: TaskMessagesResponse): boolean => q.note ? !!q.note.closed : (q.tracked_only && !q.runner) || !!q.no_runner

// A one-tap Continue (bump box) waits while a nudge to the same place is still undelivered.
export const continueWaiting = (q: TaskMessagesResponse): boolean =>
  q.messages.some((m) => m.kind === 'comment' && m.state === 'queued' && m.target === (q.note?.target ?? q.target))

// The confirm card's how line on a task waiting for his Confirm done while the nudge box shows (issue #36): the note
// goes in the box below, or, when nothing here carries it, where to tell the agent instead (its Paperclip or GitHub
// issue, else where it runs). Null keeps the stored line.
export function confirmHow(q: TaskMessagesResponse | null, agent: string): string | null {
  if (!q) return null
  if (q.no_runner === 'no_agent') return NUDGE.confirmNoAgent
  if (!nudgeClosed(q)) return NUDGE.confirmHere(agent)
  const s = q.source_status
  if (s) return NUDGE.confirmAt(agent, NUDGE.source[s.source] ?? s.source)
  return q.no_runner === 'paperclip' || q.tracked_only ? NUDGE.confirmInPaperclip(agent) : NUDGE.confirmElsewhere(agent)
}

// A row of a nudge: its queued, delivered or acted event.
export const isNudge = (row: ActivityRow): boolean => row.type === 'event' && row.message?.kind === 'comment'
