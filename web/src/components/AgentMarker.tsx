import { markerWord, type Marker } from '../brief'
import { nowSeconds } from '../format'

const CLASS: Record<Marker['state'], string> = {
  running: 'running', not_running: 'not-running', working: 'working', quiet: 'quiet', not_working: 'not-working',
  waiting: 'waiting',
}

// Whether an agent works on the task (design § The heartbeat marker): Working (green), Quiet <age> (red: still
// running, no beat for over an hour), Not working (grey), from the Worker's heartbeat state; before any beat is
// stored, Running or Not running from the Orca and Kanban links. Nothing at all when the task has no agent link.
// Waiting (grey) while a scheduled check is booked or just due (#7), in place of Not working.
export default function AgentMarker({ marker, now = nowSeconds() }: { marker: Marker | null; now?: number }) {
  if (!marker) return null
  return (
    <span className={`marker ${CLASS[marker.state]}`}>
      <span className="marker-dot" aria-hidden="true" />{markerWord(marker, now)}
    </span>
  )
}
