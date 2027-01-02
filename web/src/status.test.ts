import { expect, it } from 'vitest'
import { dayWords, FORGET_DAYS, headlineParts, keyNumber, shortDate, stuckText, waitedWords } from './status'

// 2026-12-14 10:00 WIB (03:00 UTC), a Monday.
const MON = Date.UTC(2026, 11, 14, 3, 0, 0) / 1000

it('test_forget_days_is_seven', () => {
  expect(FORGET_DAYS).toBe(7)
})

it('test_headline_parts_name_counts_and_top_epic', () => {
  expect(headlineParts({ moving: 6, waits_on_you: 1, forgotten: 16, top_epic: { key: 'DEMO-E1', title: 'Catalog', count: 8 } }))
    .toEqual({ moving: '6 moving', waiting: null, you: '1 waits on you', forgotten: '16 forgotten', top: '8 in Catalog' })
  expect(headlineParts({ moving: 0, waits_on_you: 2, forgotten: 3, top_epic: { key: null, title: null, count: 3 } }))
    .toEqual({ moving: null, waiting: null, you: '2 wait on you', forgotten: '3 forgotten', top: '3 with no epic' })
  expect(headlineParts({ moving: 2, waits_on_you: 0, forgotten: 0, top_epic: null }))
    .toEqual({ moving: '2 moving', waiting: null, you: null, forgotten: null, top: null })
  expect(headlineParts({ moving: 0, waiting: 4, waits_on_you: 0, forgotten: 0, top_epic: null })!.waiting).toBe('4 waiting')
  expect(headlineParts({ moving: 0, waiting: 0, waits_on_you: 0, forgotten: 0, top_epic: null })).toBeNull()
})

it('test_date_words_in_wib', () => {
  expect(dayWords(MON)).toBe('Monday 14 Dec')
  expect(shortDate(Date.UTC(2026, 10, 21, 20, 0, 0) / 1000)).toBe('22 Nov') // 03:00 WIB on the 22nd
  expect(waitedWords(MON - 17 * 3600, MON)).toBe('waiting 17 h')
  expect(waitedWords(MON - 50 * 60, MON)).toBe('waiting 50 min')
  expect(waitedWords(MON - 3 * 86400, MON)).toBe('waiting 3 days')
  expect(waitedWords(MON - 86400 - 3600 * 5, MON)).toBe('waiting 29 h')
})

it('test_key_number_and_stuck_text', () => {
  expect(keyNumber('DEMO-188')).toBe('#188')
  expect(keyNumber('odd')).toBe('odd')
  const nov22 = Date.UTC(2026, 10, 22, 3, 0, 0) / 1000
  expect(stuckText('Export 20 paid orders', nov22)).toBe('Export 20 paid orders. Marked in progress; nothing has moved since 22 Nov.')
  expect(stuckText('Is it wanted?', nov22)).toBe('Is it wanted? Marked in progress; nothing has moved since 22 Nov.')
})
