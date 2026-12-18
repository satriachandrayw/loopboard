// Issue #53: a file's cold first render can pass the 1000 ms default wait on a busy machine. The waits and the test
// limit live in one place each, and a wait stays well under the test limit so a stuck wait fails on its own message.
import { getConfig } from '@testing-library/react'
import { expect, it } from 'vitest'
import viteConfig from '../../vite.config.ts?raw'

it('test_waits_outlast_a_cold_first_render_and_stay_under_the_test_limit', () => {
  const wait = getConfig().asyncUtilTimeout
  const limit = Number(/testTimeout: (\d+)/.exec(viteConfig)?.[1])
  expect(wait).toBe(5000)
  expect(limit).toBe(15000)
  expect(wait * 2).toBeLessThan(limit)
})
