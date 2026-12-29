import { expect, it } from 'vitest'
import { navHref, parseRoute, redirectFor } from './nav'

it('test_old_routes_redirect_to_inbox_tabs', () => {
  expect(redirectFor('#/needs-you')).toBe('#/inbox?tab=needs')
  expect(redirectFor('#/needs-you/DEMO-3')).toBe('#/inbox?tab=needs&sel=DEMO-3')
  expect(redirectFor('#/unfiled')).toBe('#/inbox?tab=unfiled')
  expect(redirectFor('#/inbox?tab=unfiled')).toBeNull()
  expect(redirectFor('#/tasks?project=DEMO&epic=DEMO-E1&view=tasks')).toBe('#/board?project=DEMO&epic=DEMO-E1')
})

it('test_unknown_or_empty_hash_goes_to_board', () => {
  expect(redirectFor('')).toBe('#/board')
  expect(redirectFor('#/nope')).toBe('#/board')
})

it('test_filters_round_trip_through_url', () => {
  const href = navHref({ screen: 'board', project: 'DEMO', epic: 'DEMO-E1' })
  expect(href).toBe('#/board?project=DEMO&epic=DEMO-E1')
  expect(parseRoute(href, '')).toMatchObject({ screen: 'board', project: 'DEMO', epic: 'DEMO-E1' })
})

it('test_epic_param_only_on_board_route', () => {
  expect(parseRoute('#/stalled?project=DEMO&epic=DEMO-E1', '').epic).toBe('')
})

it('test_stored_project_fills_only_when_url_has_none', () => {
  expect(parseRoute('#/board', 'DEMO').project).toBe('DEMO')
  expect(parseRoute('#/board?project=SAMPLE', 'DEMO').project).toBe('SAMPLE')
  expect(parseRoute('#/stalled', 'DEMO').project).toBe('')
})

it('test_malformed_escape_falls_back_to_board', () => {
  expect(parseRoute('#/epic/%E0%A4%A', '').screen).toBe('board')
  expect(redirectFor('#/board?project=%E0%A4%A')).toBe('#/board')
})

it('test_gaps_routes_and_the_old_inbox_links', () => {
  expect(parseRoute('#/gaps', '').tab).toBe('evidence')
  expect(parseRoute('#/gaps?tab=format', '')).toMatchObject({ screen: 'gaps', tab: 'format' })
  expect(parseRoute('#/inbox?tab=nope', '').tab).toBe('needs')
  expect(parseRoute('#/inbox?tab=format', '').tab).toBe('needs')
  expect(navHref({ screen: 'gaps', tab: 'evidence', project: 'DEMO' })).toBe('#/gaps?project=DEMO&tab=evidence')
  expect(redirectFor('#/gaps?tab=format')).toBeNull()
  expect(redirectFor('#/inbox?tab=evidence')).toBe('#/gaps?tab=evidence')
  expect(redirectFor('#/inbox?tab=format&project=DEMO')).toBe('#/gaps?project=DEMO&tab=format')
  expect(redirectFor('#/inbox?tab=unfiled')).toBeNull()
})

it('test_status_route_parses_and_builds', () => {
  expect(navHref({ screen: 'status', project: 'DEMO' })).toBe('#/status?project=DEMO')
  const r = parseRoute('#/status?project=DEMO', 'SAMPLE')
  expect([r.screen, r.project, r.epic, r.key]).toEqual(['status', 'DEMO', '', null])
  expect(redirectFor('#/status?project=DEMO')).toBeNull()
  // No project in the URL: the last one picked, else the board.
  expect(parseRoute('#/status', 'SAMPLE').project).toBe('SAMPLE')
  expect(redirectFor('#/status')).toBeNull()
  expect(parseRoute('#/status', '').screen).toBe('board')
})
