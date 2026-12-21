import type { Ask } from './types'

// The task page's open asks (loopboard#58): oldest asked first, then by the number in the reply code (D-13 before
// D-14), as the server orders `open_asks`.
const codeNumber = (code: string | null) => Number(/(\d+)$/.exec(code ?? '')?.[1] ?? 0)

export function orderAsks(asks: Ask[]): Ask[] {
  return [...asks].sort((a, b) => (a.decision?.asked_at ?? 0) - (b.decision?.asked_at ?? 0)
    || codeNumber(a.reply_code) - codeNumber(b.reply_code))
}
