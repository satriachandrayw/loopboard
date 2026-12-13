import { afterEach, describe, expect, it, vi } from 'vitest'
import main from './main.tsx?raw'
import { blockPinchZoom } from './noZoom'

function touchmove(fingers: number): Event {
  const e = new Event('touchmove', { bubbles: true, cancelable: true })
  Object.defineProperty(e, 'touches', { value: { length: fingers } })
  return e
}

const fire = (target: EventTarget, e: Event) => {
  target.dispatchEvent(e)
  return e.defaultPrevented
}

describe('pinch guard', () => {
  let stop: (() => void) | null = null
  afterEach(() => {
    stop?.()
    stop = null
    vi.restoreAllMocks()
  })

  it('cancels the WebKit gesture events that drive pinch zoom on iOS', () => {
    stop = blockPinchZoom(document)
    for (const type of ['gesturestart', 'gesturechange', 'gestureend']) {
      expect(fire(document, new Event(type, { cancelable: true })), type).toBe(true)
    }
  })

  it('cancels a two-finger touchmove, which is a pinch', () => {
    stop = blockPinchZoom(document)
    expect(fire(document.body, touchmove(2))).toBe(true)
  })

  it('leaves a one-finger touchmove alone, so scrolling and drags still work', () => {
    stop = blockPinchZoom(document)
    expect(fire(document.body, touchmove(1))).toBe(false)
  })

  it('registers every listener as non-passive, or the browser ignores preventDefault', () => {
    const add = vi.spyOn(document, 'addEventListener')
    stop = blockPinchZoom(document)
    const types = add.mock.calls.map(([type]) => type)
    expect(types.sort()).toEqual(['gesturechange', 'gestureend', 'gesturestart', 'touchmove'])
    for (const [, , opts] of add.mock.calls) expect(opts).toEqual({ passive: false })
  })

  it('the returned stop removes the guard', () => {
    blockPinchZoom(document)()
    expect(fire(document, new Event('gesturestart', { cancelable: true }))).toBe(false)
    expect(fire(document.body, touchmove(2))).toBe(false)
  })

  it('the app entry turns the guard on', () => {
    expect(main).toMatch(/import \{ blockPinchZoom \} from '\.\/noZoom'/)
    expect(main).toMatch(/^blockPinchZoom\(\)$/m)
  })
})
