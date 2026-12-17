import type { ProjectContextResponse } from './types'

// A hub's name from its note path: `projects/AcmeHub.md` -> `AcmeHub`.
export function hubName(path: string): string {
  return (path.split('/').pop() ?? path).replace(/\.md$/i, '')
}

// A topic's name as it reads under its own hub: `AcmeHub - Payments` shows as `Payments` on AcmeHub's panel (the
// prefix repeats the project); any other name stays whole.
export function topicLabel(name: string, hub: string | null): string {
  if (!hub) return name
  const prefix = `${hubName(hub)} - `
  const rest = name.startsWith(prefix) ? name.slice(prefix.length).trim() : ''
  return rest || name
}

// The context read's body, or null when it is not one (an older Worker without the route answers 404).
export function asContext(v: unknown): ProjectContextResponse | null {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return null
  const r = v as Partial<ProjectContextResponse>
  if (!r.project || typeof r.project !== 'object' || !('context' in r)) return null
  if (r.context !== null && (typeof r.context !== 'object' || !Array.isArray(r.context?.topics))) return null
  return r as ProjectContextResponse
}
