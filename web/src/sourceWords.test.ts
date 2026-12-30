// No screen decides by a source's name (docs/rules-by-kind.md): sourceWords.ts holds the words, the Worker says the kind.
/// <reference types="vite/client" />
import { expect, it } from 'vitest'
import { answerIn, answerPlace, answerWhere, itemKind, itemName, linkRow, linkWords, originName, placeKind, shortKind } from './sourceWords'

const FILES = import.meta.glob(['./**/*.ts', './**/*.tsx', '!./**/*.test.*', '!./test/**'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>
// A whole string, an object key or a property that is a source's name, or a pattern that starts with one.
const NAMED = /(['"`])(orca|kanban|github|github-issues|paperclip|hermes|hermes-asks|hermes-threads|asks|wiki|orca_chat|orca_worker|telegram)\1|[/'"`]\^?(orca|kanban|github|paperclip|hermes):|\.(orca|kanban|github|paperclip|hermes)\b/
// `via`: how an answer came, a stored value read as words. NAMES in activity.ts spell names right (`github` -> GitHub).
const STAYS: Record<string, RegExp> = {
  './decisionCopy.ts': /via === 'telegram'/,
  './types.ts': /^\s+(kind|answered_via|runner|no_runner)\??: '/,
  // A part of the Sandboxes report, as its script sends it.
  './plugins/sandboxes/words.ts': /^(export type Part|const PARTS: Part\[\]) = /,
}

const found = (path: string, text: string) => text.split('\n').flatMap((line, i) =>
  NAMED.test(line.replace(/\/\/ .*$/, '')) && !STAYS[path]?.test(line) ? [`${path}:${i + 1} ${line.trim().slice(0, 100)}`] : [])

it('test_only_source_words_names_a_source', () => {
  expect(Object.keys(FILES).length).toBeGreaterThan(80)
  expect(Object.entries(FILES).filter(([p]) => p !== './sourceWords.ts').flatMap(([p, text]) => found(p, text))).toEqual([])
})

it('test_the_check_finds_a_new_rule', () => {
  for (const line of ["if (l.source === 'github') return", 'const x = links?.kanban', "new Set(['orca'])", 'ref.replace(/^paperclip:/, "")']) {
    expect(found('./x.ts', line)).toHaveLength(1)
  }
  expect(found('./x.ts', "const text = 'Sent to Paperclip' // 'github'")).toEqual([])
})

it('test_a_source_without_words_reads_by_its_kind', () => {
  expect(linkWords('my-desk', 'change', 2)).toBe('⑂ 2 My desk changes')
  expect(linkWords('my-desk', 'work', 1)).toBe('◎ 1 My desk item')
  expect(linkWords('asks', 'question', 2)).toBe('2 asks')
  expect(linkRow('my-desk', 'request')).toEqual(['◉', 'My desk request'])
  expect([itemKind('my-desk', 'run'), shortKind('my-desk', 'follow_up')]).toEqual(['My desk run', 'My desk follow-up'])
  expect([answerPlace('my-desk'), answerWhere('my-desk'), answerPlace(null)]).toEqual(['My desk', 'in My desk', 'its source'])
  expect([originName('orca:bot#7/x'), originName('my-desk:W-1')]).toEqual(['Orca item 7, worker', 'my-desk:W-1'])
})

it('test_a_record_is_named_by_the_id_its_source_knows', () => {
  expect([itemName('paperclip', 'OPS-12'), itemName('orca', 'pinot#7'), itemName('github', 'acme/app#7'), itemName('hermes-asks', 'D-5'), itemName('my-desk', 'W-1')])
    .toEqual(['Paperclip issue OPS-12', 'Orca item 7', 'GitHub PR acme/app#7', 'Hermes ask D-5', 'My desk W-1'])
  expect([placeKind('chat', 'hermes-asks'), placeKind('topic', 'orca'), placeKind('job', 'orca'), placeKind('chat', 'my-desk'), placeKind('chat', undefined)])
    .toEqual(['orca_chat', 'telegram', 'job', 'chat', 'chat'])
  expect([answerIn('paperclip'), answerIn('my-desk'), answerIn(undefined)]).toEqual(['answer in Paperclip', 'answer its question', 'answer its question'])
})
