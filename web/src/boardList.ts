// The phone's board list (GitHub issue #52, the owner's pick L1): at 640 px and below, the epics board and an epic's
// task board are one list grouped by column instead of one column behind tabs. Wider screens keep the columns.
import { useState } from 'react'
import { waitKind } from './format'
import { rowSign } from './rowSign'
import type { Card, TaskView } from './types'

// The epic card's Move menu, shared by the board card and the list row.
export const EPIC_MOVES: Record<string, { label: string; column: string }[]> = {
  backlog: [{ label: 'Todo', column: 'todo' }, { label: 'Canceled', column: 'canceled' }],
  todo: [{ label: 'Backlog', column: 'backlog' }, { label: 'Canceled', column: 'canceled' }],
}

// Folded until he opens them: parked ideas and finished work.
const FOLDED_FIRST = ['backlog', 'done']

// The amber On you on an epic card (the board card's own rule): a human waiter on an epic that is neither parked nor done.
export const epicOnYou = (c: Card) => c.column !== 'backlog' && c.column !== 'done' && waitKind(c.waiting_on) === 'human'

// A task row waits on him when its one sign is amber (On you, or awaiting your confirmation): the group header counts
// exactly these, so the header and the rows never disagree.
export const taskOnYou = (t: TaskView, now: number) => rowSign(t, now)?.look === 'flag-you'

// Group order: open groups holding something that waits on him first, the rest in the board's order, Backlog and
// Done (folded by default) last. Stable, so equal groups keep the board's order.
export function orderGroups<G extends { column: string; you: number }>(groups: G[]): G[] {
  const rank = (g: G) => (FOLDED_FIRST.includes(g.column) ? 2 : g.you > 0 ? 0 : 1)
  return groups.map((g, i) => ({ g, i })).sort((a, b) => rank(a.g) - rank(b.g) || a.i - b.i).map((x) => x.g)
}

const foldKey = (board: 'epics' | 'tasks') => `loopboard.listFold.${board}`

function readFold(board: 'epics' | 'tasks'): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(foldKey(board)) ?? 'null')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : FOLDED_FIRST
  } catch {
    return FOLDED_FIRST
  }
}

// Which groups are folded, remembered per board kind on this device.
export function useListFold(board: 'epics' | 'tasks'): [string[], (column: string) => void] {
  const [folded, setFolded] = useState<string[]>(() => readFold(board))
  const toggle = (column: string) => {
    const next = folded.includes(column) ? folded.filter((c) => c !== column) : [...folded, column]
    setFolded(next)
    localStorage.setItem(foldKey(board), JSON.stringify(next))
  }
  return [folded, toggle]
}
