// The words of a title that follow the key in a link (loopboard#120): `#/task/DEMO-14/fix-the-upload-page`.
// They are for people only. The key alone decides what opens, so a link with old, wrong or no words opens the same page.

const WORDS = 8
const LENGTH = 60
// Words that say nothing at the end of a cut title, English and Indonesian.
const HANGING = new Set(('a an and as at but by for from if in into is of on or per than that the to when with '
  + 'agar atau bagi dalam dan dari dengan di ini itu jika kalau karena ke oleh pada saat supaya tanpa untuk yang').split(' '))

// A few plain words: only a-z, 0-9 and single dashes, so no chat app cuts, escapes or restyles the link.
// '' when nothing of the title can be written that way.
export function titleWords(title: string): string {
  const words = title
    .normalize('NFKD').replace(/\p{M}/gu, '') // é -> e
    .replace(/(\p{L})['’‘`](?=\p{L})/gu, '$1') // don't -> dont, Jum'at -> Jumat
    .replace(/(\d)[.,](?=\d{3}(?!\d))/g, '$1') // 1.500.000 -> 1500000
    .toLowerCase()
    .split(/[^a-z0-9]+/).filter(Boolean)
  const kept = words.slice(0, WORDS)
  while (kept.length > 1 && kept.join('-').length > LENGTH) kept.pop()
  if (kept.length < words.length) while (kept.length > 1 && HANGING.has(kept[kept.length - 1])) kept.pop()
  return kept.join('-').slice(0, LENGTH)
}

export function detailHref(screen: 'task' | 'epic', key: string, title?: string | null): string {
  const words = title ? titleWords(title) : ''
  return `#/${screen}/${encodeURIComponent(key)}${words && `/${words}`}`
}
