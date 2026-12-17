import { expect, it } from 'vitest'
import { formatLabel } from './filingFormat'

it('test_writing_standard_chips_say_what_the_standard_wants', () => {
  expect(formatLabel('goal_plain')).toBe('Goal is not one short sentence')
  expect(formatLabel('description_plain')).toBe('Description is not 2-5 short plain sentences')
  expect(formatLabel('done_plain')).toBe('Done when is not 1-5 short outcomes')
  expect(formatLabel('check')).toBe('No one check at the end')
})
