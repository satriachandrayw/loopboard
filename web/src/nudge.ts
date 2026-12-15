// The nudge's rules (design F § The nudge, plan slice 3): a short note from the task page to the agent that owns
// the task, queued as a runner-queue `comment`. Components/NudgeBox.tsx renders it; activityRow.ts words its rows.
import { personName } from './activity'
import type { Marker } from './brief'
import { NUDGE, QUEUE } from './runnerQueueCopy'
import type { ActivityRow, TaskLink, TaskMessagesResponse } from './types'

// The agent the task's links name (`agent:bot` -> Bot), else undefined.
export const agentName = (marker: Marker | null): string | undefined =>
  marker?.agent ? personName(`agent:${marker.agent}`) : undefined

// Who the nudge reaches, as a name: the agent the task's links name, else its runner (Orca, Hermes).
export function nudgeAgent(marker: Marker | null, q: Pick<TaskMessagesResponse, 'runner'> | null): string {
  return agentName(marker) ?? ((q?.runner && (QUEUE.runner[q.runner] ?? q.runner)) || 'the agent')
}

const AGENT_SOURCES = new Set(['orca', 'kanban'])
const CLOSED = new Set(['done', 'canceled'])

// The line under the box: the agent is working; every agent record is closed, so the runner reopens one (state c);
// else where it goes (an agent stopped to wait for the owner keeps its record open: state a).
export function nudgeHint(marker: Marker | null, q: Pick<TaskMessagesResponse, 'runner' | 'target'>, agent: string,
  links: Pick<TaskLink, 'source' | 'category'>[]): string {
  // A quiet run (heartbeat: open but silent for over an hour) is not claimed as working: the hint says where it goes.
  if (marker?.state === 'running' || marker?.state === 'working') return NUDGE.working(agent)
  const open = links.some((l) => AGENT_SOURCES.has(l.source) && !CLOSED.has(l.category))
  if ((marker?.state === 'not_running' || marker?.state === 'not_working') && !open) return NUDGE.notWorking(agent)
  return NUDGE.goesTo(q.runner ? (QUEUE.runner[q.runner] ?? q.runner) : agent, q.target ?? '')
}

// The box shows while the switch is on, for a session that may send, on a task an agent owns. A task tracked only
// (Paperclip) shows it disabled with the refusal and its source link; with no runner at all there is nothing to act
// on, so no box.
export const nudgeShown = (on: boolean, q: TaskMessagesResponse | null): q is TaskMessagesResponse =>
  on && !!q && q.can_send && (!!q.runner || q.tracked_only)

// A row of a nudge: its queued, delivered or acted event.
export const isNudge = (row: ActivityRow): boolean => row.type === 'event' && row.message?.kind === 'comment'
