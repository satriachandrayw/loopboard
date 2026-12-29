import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import EvidenceBlock from './EvidenceBlock'
import type { DocLink, TaskEvidence } from '../types'

afterEach(cleanup)

// The review evidence GET /api/tasks/{key} returns (docs/api.md).
const REVIEW: TaskEvidence = {
  stage: 'review', missing: ['pr'],
  checks: [
    { rule: 'tracker', ok: true, ref: 'github-issues:acme/app#12' },
    { rule: 'design_or_plan', ok: true, ref: 'designs/Checkout - Design.md', from: 'epic' },
    { rule: 'pr', ok: false },
  ],
  exempt: [],
}

it('test_evidence_block_rows_in_rule_order', () => {
  render(<EvidenceBlock evidence={REVIEW} />)
  const block = screen.getByRole('list', { name: 'Evidence' })
  const rows = within(block).getAllByRole('listitem')
  expect(rows).toHaveLength(3)
  expect(rows.map((r) => r.getAttribute('data-rule'))).toEqual(['tracker', 'design_or_plan', 'pr'])
  expect(rows[0].textContent).toContain('github-issues:acme/app#12')
  expect(rows[0].className).toContain('ok')
  expect(rows[1].textContent).toContain('designs/Checkout - Design.md')
  expect(rows[1].textContent).toContain('from the epic')
  expect(rows[1].textContent).toContain('Design or plan')
  expect(rows[2].textContent).toContain('No pull request linked')
  expect(rows[2].className).toContain('missing')
})

it('test_evidence_block_exempt_rows_say_why', () => {
  render(<EvidenceBlock evidence={{
    stage: 'in_progress', missing: [],
    checks: [{ rule: 'tracker', ok: true, ref: 'github-issues:acme/app#2' }, { rule: 'pr', ok: true, ref: 'github:1' }],
    exempt: [{ rule: 'design_or_plan', why: 'collection' }, { rule: 'agent', why: 'tracker_blocked' }],
  }} />)
  const rows = within(screen.getByRole('list', { name: 'Evidence' })).getAllByRole('listitem')
  expect(rows.map((r) => r.getAttribute('data-rule'))).toEqual(['tracker', 'design_or_plan', 'agent', 'pr'])
  expect(rows[1].textContent).toContain('Its epic is a collection of small fixes: no design or plan needed')
  expect(rows[2].textContent).toContain('Its tracker issue is blocked: no agent needed')
  expect(rows[2].className).toContain('exempt')
})

it('test_evidence_block_unknown_kind_and_empty', () => {
  render(<EvidenceBlock evidence={{ stage: 'review', missing: ['pr_or_artifact'], checks: [{ rule: 'pr_or_artifact', ok: false }],
    exempt: [{ rule: 'tracker', why: 'no_repo' }] }} />)
  const rows = within(screen.getByRole('list', { name: 'Evidence' })).getAllByRole('listitem')
  expect(rows.map((r) => r.textContent)).toEqual([
    expect.stringContaining('This project has no repo: no tracker issue needed'),
    expect.stringContaining('No pull request or artifact linked'),
  ])
  cleanup()
  const { container } = render(<EvidenceBlock evidence={null} />)
  expect(container.innerHTML).toBe('')
})

const NOTE = (ref: string, role = 'design'): DocLink => ({ kind: 'note', ref, title: ref, role, added_by: 'hermes', added_at: 1 })
const CFG = { vault: 'team-notes', prefix: 'wiki/' }

it('test_evidence_note_rows_open_in_obsidian_and_keep_the_path_as_text', () => {
  render(<EvidenceBlock evidence={REVIEW} docs={[NOTE('designs/Checkout - Design.md')]} cfg={CFG} />)
  const rows = within(screen.getByRole('list', { name: 'Evidence' })).getAllByRole('listitem')
  const open = within(rows[1]).getByRole('link', { name: 'Open designs/Checkout - Design.md in Obsidian' })
  expect(open.getAttribute('href')).toBe('obsidian://open?vault=team-notes&file=wiki%2Fdesigns%2FCheckout%20-%20Design')
  expect(within(rows[1]).getByText('designs/Checkout - Design.md').tagName).toBe('SPAN')
  expect(within(rows[0]).queryByRole('link')).toBeNull()
})

it('test_evidence_refs_that_are_not_notes_get_no_obsidian_link', () => {
  const url: DocLink = { ...NOTE('designs/Checkout - Design.md'), kind: 'url' }
  render(<EvidenceBlock evidence={REVIEW} docs={[url]} cfg={CFG} />)
  expect(screen.queryAllByRole('link')).toHaveLength(0)
})

it('test_evidence_without_a_vault_renders_exactly_as_before', () => {
  const { container: before } = render(<EvidenceBlock evidence={REVIEW} />)
  const html = before.innerHTML
  cleanup()
  const { container } = render(<EvidenceBlock evidence={REVIEW} docs={[NOTE('designs/Checkout - Design.md')]} cfg={null} />)
  expect(container.innerHTML).toBe(html)
  expect(screen.queryAllByRole('link')).toHaveLength(0)
})
