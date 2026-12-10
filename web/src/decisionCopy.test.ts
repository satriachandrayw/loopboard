import { expect, it } from 'vitest'
import { ANSWER, byCopy, viaCopy } from './decisionCopy'

it('maps the stored via to plain words', () => {
  expect(viaCopy('telegram')).toBe('via Telegram')
  expect(viaCopy('loopboard')).toBe('in Loopboard')
  expect(viaCopy('email')).toBe('via email')
  expect(viaCopy(null)).toBe('')
})

it('strips the human: and agent: prefixes and hides the owner name', () => {
  expect(byCopy('human:Sam')).toBe('')
  expect(byCopy('human:owner')).toBe('')
  expect(byCopy('agent:bot')).toBe('by bot')
  expect(byCopy(null)).toBe('')
})

it('the already-answered line has no raw prefixes', () => {
  expect(ANSWER.already('human:Sam', 'telegram', 'CSV')).toBe('Already answered via Telegram: CSV')
  expect(ANSWER.already('agent:bot', 'loopboard', 'CSV')).toBe('Already answered by bot in Loopboard: CSV')
})

it('the answered line reads in plain words', () => {
  expect(ANSWER.answered('JSON', 'human:owner', 'loopboard', 'just now')).toBe('Answered: JSON · in Loopboard · just now')
  expect(ANSWER.answered('JSON', null, null, 'just now')).toBe('Answered: JSON · just now')
})
