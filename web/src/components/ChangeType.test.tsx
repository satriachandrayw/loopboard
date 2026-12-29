import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { ChangeTypeSelect, ChangeTypeTag, FormatChip, FormatGaps } from './ChangeType'
import { stubApi } from '../test/api'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('test_tag_shows_type_class_and_source', () => {
  const { container, rerender } = render(<ChangeTypeTag v={{ change_type: 'bug', change_class: 'operational',
    change_type_source: 'commit_prefix' }} />)
  const tag = container.querySelector('.ct')!
  expect(tag.textContent).toBe('bug')
  expect(tag.className).toContain('ct-operational')
  expect(tag.getAttribute('title')).toBe('Operational · bug · from the commit prefix')
  rerender(<ChangeTypeTag v={{ change_type: 'enhancement', change_class: 'initiative', change_type_source: 'ai',
    change_type_confidence: 0.42 }} />)
  expect(container.querySelector('.ct')!.textContent).toBe('enhancement?')
  expect(container.querySelector('.ct')!.getAttribute('title')).toBe('Initiative · enhancement · set by AI (42%)')
  // at the 0.5 cut (D-6165) the AI type stands: no `?`
  rerender(<ChangeTypeTag v={{ change_type: 'chore', change_class: 'operational', change_type_source: 'ai',
    change_type_confidence: 0.5 }} />)
  expect(container.querySelector('.ct')!.textContent).toBe('chore')
  rerender(<ChangeTypeTag v={{ change_type: null }} />)
  expect(container.querySelector('.ct')).toBeNull()
})

it('test_format_chip_counts_gaps_with_tooltip', () => {
  const { container } = render(<FormatChip missing={['epic', 'duplicate']} v={{ likely_duplicate_of: 'DEMO-2' }} />)
  const chip = container.querySelector('.fmt-chip')!
  expect(chip.textContent).toBe('2 to file')
  expect(chip.getAttribute('title')).toBe('No epic\nLikely duplicate of DEMO-2: link recurring upkeep to its standing task')
})

it('test_select_patches_a_manual_type_and_auto_clears', async () => {
  const f = stubApi({ '/api/tasks/DEMO-1': {} })
  const changed = vi.fn()
  render(<ChangeTypeSelect path="/api/tasks/DEMO-1" v={{ change_type: 'bug', change_type_source: 'commit_prefix' }}
    onChanged={changed} />)
  const select = screen.getByRole('combobox', { name: 'Change type' })
  await userEvent.selectOptions(select, 'tech-debt')
  await vi.waitFor(() => expect(changed).toHaveBeenCalledTimes(1))
  const patch = f.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === 'PATCH')!
  expect(JSON.parse((patch[1] as RequestInit).body as string)).toEqual({ change_type: 'tech-debt' })
  await userEvent.selectOptions(select, '')
  await vi.waitFor(() => expect(changed).toHaveBeenCalledTimes(2))
  const last = f.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === 'PATCH').at(-1)!
  expect(JSON.parse((last[1] as RequestInit).body as string)).toEqual({ change_type: null })
})

it('test_format_gaps_keep_the_notes_for_agents_apart', () => {
  const { container } = render(<FormatGaps missing={['epic']} notes={['owner', 'check']} />)
  expect([...container.querySelectorAll('li')].map((l) => l.textContent)).toEqual(['No epic'])
  expect(container.querySelector('.fmt-notes')!.textContent).toBe('For agents: No owner · No one check at the end')
  cleanup()
  expect(render(<FormatGaps missing={[]} />).container.textContent).toBe('No part is missing')
})
