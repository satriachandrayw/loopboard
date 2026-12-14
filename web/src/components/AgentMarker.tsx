import type { Marker } from '../brief'

// Whether an agent works on the task, from its Orca and Kanban links only (slice 1: no heartbeat yet, so no
// Quiet state). Nothing at all when the task has no agent link.
export default function AgentMarker({ marker }: { marker: Marker | null }) {
  if (!marker) return null
  const running = marker.state === 'running'
  return (
    <span className={`marker ${running ? 'running' : 'not-running'}`}>
      <span className="marker-dot" aria-hidden="true" />{running ? 'Running' : 'Not running'}
    </span>
  )
}
