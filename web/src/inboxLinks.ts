// Links within the Inbox's Needs you list (GitHub issue #38). The sort is a URL word (`sort=oldest|newest`, oldest
// is the default and is left out of the URL); the server reads it as asc|desc.
import { navHref } from './nav'

export type SortName = 'oldest' | 'newest'

const query = (hash: string) => new URLSearchParams(hash.includes('?') ? hash.slice(hash.indexOf('?') + 1) : '')

export const sortOf = (hash: string): SortName => (query(hash).get('sort') === 'newest' ? 'newest' : 'oldest')

// The same href with the list's sort word, when it is not the default (oldest first stays out of the URL).
export const withSort = (href: string, hash: string): string =>
  sortOf(hash) === 'newest' ? `${href}${href.includes('?') ? '&' : '?'}sort=newest` : href

// A row selected in the list: the list's project and sort stay, so the click does not reload the list in another
// order or for another project. A link to one row from elsewhere (NeedsYou's needsYouHref) keeps the default order.
export function selectedHref(ref: string, hash: string): string {
  const href = navHref({ screen: 'inbox', tab: 'needs', sel: ref, project: query(hash).get('project') ?? undefined })
  return withSort(href, hash)
}
