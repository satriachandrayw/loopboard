import { Circle, CircleCheck, CircleDashed, CircleDot, CircleOff, Hourglass, type LucideIcon } from 'lucide-react'

// A board column's icon, as the sidebar draws an epic's (issue #40 uses it for the epic's and each task's status).
const ICON: Record<string, LucideIcon> = {
  backlog: Circle, todo: Circle, in_progress: CircleDashed, waiting: Hourglass, review: CircleDot, done: CircleCheck, canceled: CircleOff,
}

export default function ColumnIcon({ column, className }: { column: string; className?: string }) {
  const I = ICON[column] ?? Circle
  return <I className={className ?? 'col-icon'} aria-hidden="true" />
}
