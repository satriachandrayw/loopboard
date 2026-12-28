import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import NoEpic from './NoEpic'

afterEach(cleanup)

const stub = (ok = true) => {
  const f = vi.fn(async (_u: string, _i?: RequestInit) => new Response('{}', { status: ok ? 200 : 500, headers: { 'Content-Type': 'application/json' } }))
  vi.stubGlobal('fetch', f)
  return f
}

test('test_a_task_without_an_epic_can_be_said_to_fit_none', async () => {
  const f = stub()
  const onChanged = vi.fn()
  render(<NoEpic taskKey="DEMO-1" noEpic={false} onChanged={onChanged} />)
  expect(screen.getByText('No epic')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'It fits no epic' }))
  await waitFor(() => expect(onChanged).toHaveBeenCalled())
  expect(f.mock.calls[0][0]).toBe('/api/tasks/DEMO-1')
  expect(JSON.parse(String(f.mock.calls[0][1]!.body))).toEqual({ no_epic: true })
})

test('test_that_word_shows_and_can_be_taken_back', async () => {
  const f = stub()
  render(<NoEpic taskKey="DEMO-1" noEpic onChanged={() => {}} />)
  expect(screen.getByText('Fits no epic')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'It needs an epic' }))
  await waitFor(() => expect(JSON.parse(String(f.mock.calls[0][1]!.body))).toEqual({ no_epic: false }))
})

test('test_a_failed_save_says_so', async () => {
  stub(false)
  render(<NoEpic taskKey="DEMO-1" noEpic={false} onChanged={() => {}} />)
  fireEvent.click(screen.getByRole('button'))
  expect((await screen.findByRole('alert')).textContent).toBe('Could not save.')
})
