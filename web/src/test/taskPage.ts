import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

// The task page's Details panel (loopboard#55): on the page, its key facts shown and "All details" opening the rest in
// place. Returns the panel, opened.
export async function openDetails(): Promise<HTMLElement> {
  const panel = await screen.findByRole('region', { name: 'Details' })
  const all = within(panel).queryByRole('button', { name: /^All details/ })
  if (all) await userEvent.click(all)
  return panel
}

// The task page's actions panel (loopboard#55, design A3): the row, and More opened when `more` is set.
export async function actionsPanel(more = false): Promise<HTMLElement> {
  const panel = await screen.findByRole('region', { name: 'Actions' })
  if (more) {
    const btn = within(panel).queryByRole('button', { name: /^More/ })
    if (btn) await userEvent.click(btn)
  }
  return panel
}

// The nudge's note (loopboard#55): Nudge in the actions panel opens it in place; returns the form `Nudge <agent>`.
export async function openNudge(agent: string): Promise<HTMLElement> {
  const open = screen.queryByRole('form', { name: `Nudge ${agent}` })
  if (open) return open
  const panel = await actionsPanel()
  let btn = within(panel).queryByRole('button', { name: 'Nudge' })
  if (!btn) btn = within(await actionsPanel(true)).getByRole('button', { name: 'Nudge' })
  await userEvent.click(btn)
  return screen.findByRole('form', { name: `Nudge ${agent}` })
}
