import { cleanup, render } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { markerNote, markerWord } from '../brief'
import css from '../screens/taskDetail.css?raw'
import AgentMarker from './AgentMarker'

afterEach(cleanup)

it('test_no_marker_without_agent_links', () => {
  const { container } = render(<AgentMarker marker={null} />)
  expect(container.innerHTML).toBe('')
  expect(markerNote(null, 100)).toBeNull()
})

it('test_marker_running_and_not_running_words', () => {
  const { container, rerender } = render(<AgentMarker marker={{ state: 'running', agent: 'bot', at: 40 }} />)
  const m = container.querySelector('.marker')!
  expect(m.textContent).toBe('Running')
  expect(m.className).toBe('marker running')
  rerender(<AgentMarker marker={{ state: 'not_running', agent: 'bot', at: 40 }} />)
  expect(container.querySelector('.marker')!.textContent).toBe('Not running')
  expect(container.querySelector('.marker')!.className).toBe('marker not-running')
})

it('test_marker_notes', () => {
  expect(markerNote({ state: 'running', agent: 'bot', at: 100 }, 100 + 120)).toBe('bot · last activity 2m ago')
  expect(markerNote({ state: 'running', agent: 'bot', at: 100 }, 110)).toBe('bot · last activity just now')
  expect(markerNote({ state: 'running', agent: null, at: 100 }, 220)).toBe('Last activity 2m ago')
  const at = Date.UTC(2026, 11, 14, 10, 46) / 1000  // 17:46 WIB
  expect(markerNote({ state: 'not_running', agent: 'bot', at }, at + 60)).toBe('bot stopped · last activity 17:46')
  expect(markerNote({ state: 'not_running', agent: null, at }, at + 60)).toBe('Stopped · last activity 17:46')
})

// Slice 4: the heartbeat's three states (design § The heartbeat marker).
it('test_marker_words_and_colours', () => {
  const now = 50_000
  const { container, rerender } = render(<AgentMarker marker={{ state: 'working', agent: 'bot', at: now - 120, note: 'x' }} now={now} />)
  const m = () => container.querySelector('.marker')!
  expect([m().textContent, m().className]).toEqual(['Working', 'marker working'])
  rerender(<AgentMarker marker={{ state: 'quiet', agent: 'bot', at: now - 7200, note: null }} now={now} />)
  expect([m().textContent, m().className]).toEqual(['Quiet 2 h', 'marker quiet'])
  rerender(<AgentMarker marker={{ state: 'quiet', agent: 'bot', at: now - 6000, note: null }} now={now} />)
  expect(m().textContent).toBe('Quiet 1 h 40 m')
  rerender(<AgentMarker marker={{ state: 'quiet', agent: 'bot', at: null, note: null }} now={now} />)
  expect(m().textContent).toBe('Quiet no beat')
  rerender(<AgentMarker marker={{ state: 'not_working', agent: 'bot', at: now - 60, note: null }} now={now} />)
  expect([m().textContent, m().className]).toEqual(['Not working', 'marker not-working'])
  expect(m().querySelector('.marker-dot')).not.toBeNull()
})

it('test_heartbeat_notes', () => {
  const now = Date.UTC(2026, 11, 14, 10, 46) / 1000  // 17:46 WIB
  expect(markerNote({ state: 'working', agent: 'bot', at: now - 120, note: 'walk 12 of 20 cases' }, now))
    .toBe('bot · beat 2 min ago · \u201cwalk 12 of 20 cases\u201d')
  expect(markerNote({ state: 'working', agent: 'bot', at: now - 20, note: null }, now)).toBe('bot · beat just now')
  expect(markerNote({ state: 'quiet', agent: 'bot', at: now - 7200, note: null }, now)).toBe('bot · last beat 2 h ago')
  expect(markerNote({ state: 'quiet', agent: 'bot', at: null, note: null }, now)).toBe('bot · no beat yet')
  expect(markerNote({ state: 'not_working', agent: 'bot', at: now - 600, note: null }, now)).toBe('bot stopped · last beat 17:36')
  expect(markerNote({ state: 'not_working', agent: null, at: now - 600, note: null }, now)).toBe('Stopped · last beat 17:36')
})

it('test_idle_note_says_idle_stopped_note_says_stopped', () => {
  // #27: a worker waiting at its prompt is idle, not stopped; the marker word stays Not working for both.
  const now = Date.UTC(2026, 11, 14, 10, 46) / 1000  // 17:46 WIB
  const idle = { state: 'not_working' as const, agent: 'bot', at: now - 600, note: null, idle: true }
  expect(markerNote(idle, now)).toBe('bot idle · last beat 17:36')
  expect(markerNote({ ...idle, agent: null }, now)).toBe('Idle · last beat 17:36')
  expect(markerWord(idle, now)).toBe('Not working')
  const stopped = { state: 'not_working' as const, agent: 'bot', at: now - 600, note: null }
  expect(markerNote(stopped, now)).toBe('bot stopped · last beat 17:36')
  expect(markerNote({ ...stopped, idle: false }, now)).toBe('bot stopped · last beat 17:36')
  expect(markerWord(stopped, now)).toBe('Not working')
  // no beat: no idle or stopped claim
  expect(markerNote({ ...idle, at: null }, now)).toBe('bot · no beat yet')
})

it('test_quiet_is_red_not_amber', () => {
  // Amber stays reserved for "waits on you": the quiet marker is drawn in the red token only.
  const rules = [...css.matchAll(/([^{}]*\.marker\.quiet[^{}]*)\{([^}]*)\}/g)].map((m) => m[2])
  expect(rules.length).toBeGreaterThan(0)
  expect(rules.join(' ')).toContain('var(--red)')
  expect(rules.join(' ')).not.toMatch(/amber|--you|orange|#f59e0b|#b45309/)
  // and the working marker stays green
  expect(css).toMatch(/\.marker\.working[^{]*\{[^}]*var\(--green\)/)
})
