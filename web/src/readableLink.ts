// The words of a title that follow the key in a link (loopboard#120): `#/task/DEMO-14/fix-the-upload-page`.
// They are for people only. The key alone decides what opens, so a link with old, wrong or no words opens the same page.

const WORDS = 6
const LENGTH = 48

// A few plain words: only a-z, 0-9 and single dashes, so no chat app cuts, escapes or restyles the link.
// '' when nothing of the title can be written that way.
export function titleWords(title: string): string {
  const words = title
    .normalize('NFKD').replace(/\p{M}/gu, '') // é -> e
    .replace(/(\p{L})['’‘`](?=\p{L})/gu, '$1') // don't -> dont, Jum'at -> Jumat
    .replace(/(\d)[.,](?=\d{3}(?!\d))/g, '$1') // 1.500.000 -> 1500000
    .toLowerCase()
    .split(/[^a-z0-9]+/).filter(Boolean).slice(0, WORDS)
  let out = ''
  for (const w of words) {
    const next = out ? `${out}-${w}` : w.slice(0, LENGTH)
    if (next.length > LENGTH) break
    out = next
  }
  return out
}

export function detailHref(screen: 'task' | 'epic', key: string, title?: string | null): string {
  const words = title ? titleWords(title) : ''
  return `#/${screen}/${encodeURIComponent(key)}${words && `/${words}`}`
}
