import { expect, it } from 'vitest'
import { optionIndex as recommendedIndex } from './decisionPick'

const OPTS = ['a) Push both; restart later', 'b) Push one now', 'c) Wait']

it('a letter pick names the option at that place', () => {
  expect(recommendedIndex(OPTS, 'b')).toBe(1)
  expect(recommendedIndex(OPTS, 'B')).toBe(1)
  // Options without their own "a)" prefix: the letter still counts from the first option.
  expect(recommendedIndex(['yes', 'no'], 'b')).toBe(1)
})

it('a text pick names the option with that exact text', () => {
  expect(recommendedIndex(OPTS, 'c) Wait')).toBe(2)
  expect(recommendedIndex(['yes', 'no'], 'no')).toBe(1)
})

it('exact text wins over a letter', () => {
  expect(recommendedIndex(['b', 'a'], 'a')).toBe(1)
})

it('no pick, or a pick that names nothing, gives no option', () => {
  expect(recommendedIndex(OPTS, null)).toBeNull()
  expect(recommendedIndex(OPTS, '')).toBeNull()
  expect(recommendedIndex(OPTS, 'd')).toBeNull()
  expect(recommendedIndex(OPTS, 'maybe')).toBeNull()
  expect(recommendedIndex([], 'a')).toBeNull()
})

it('an answer names its option the same way (Other words name none)', () => {
  expect(recommendedIndex(OPTS, 'b) Push one now')).toBe(1)
  expect(recommendedIndex(OPTS, 'push both, but restart tonight')).toBeNull()
})
