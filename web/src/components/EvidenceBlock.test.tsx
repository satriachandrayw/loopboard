import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import EvidenceBlock from './EvidenceBlock'
import type { TaskEvidence } from '../types'

afterEach(cleanup)

// The review evidence GET /api/tasks/{key} returns (docs/api.md).
const REVIEW: TaskEvidence = {
  stage: 'review', missing: ['plan', 'pr'],
  checks: [
    { rule: 'tracker', ok: true, ref: 'github-issues:acme/app#12' },
    { rule: 'design', ok: true, ref: 'designs/Checkout - Design.md', from: 'epic' },
    { rule: 'plan', ok: false },
    { rule: 'pr', ok: false },
  ],
  exempt: [],
}

it('test_evidence_block_rows_in_rule_order', () => {
  render(<EvidenceBlock evidence={REVIEW} />)
  const block = screen.getByRole('list', { name: 'Evidence' })
  const rows = within(block).getAllByRole('listitem')
  expect(rows).toHaveLength(4)
  expect(rows.map((r) => r.getAttribute('data-rule'))).toEqual(['tracker', 'design', 'plan', 'pr'])
  expect(rows[0].textContent).toContain('github-issues:acme/app#12')
  expect(rows[0].className).toContain('ok')
  expect(rows[1].textContent).toContain('designs/Checkout - Design.md')
  expect(rows[1].textContent).toContain('from the epic')
  expect(rows[2].textContent).toContain('No plan note linked')
  expect(rows[2].className).toContain('missing')
  expect(rows[3].textContent).toContain('No pull request linked')
})

it('test_evidence_block_exempt_rows_say_why', () => {
  render(<EvidenceBlock evidence={{
    stage: 'in_progress', missing: [],
    checks: [{ rule: 'tracker', ok: true, ref: 'github-issues:acme/app#2' }, { rule: 'design', ok: true, ref: 'd.md', from: 'task' },
      { rule: 'plan', ok: true, ref: 'p.md', from: 'task' }],
    exempt: [{ rule: 'agent', why: 'owner_work' }],
  }} />)
  const rows = within(screen.getByRole('list', { name: 'Evidence' })).getAllByRole('listitem')
  expect(rows.map((r) => r.getAttribute('data-rule'))).toEqual(['tracker', 'design', 'plan', 'agent'])
  expect(rows[3].textContent).toContain('Done by the owner: no agent needed')
  expect(rows[3].className).toContain('exempt')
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
