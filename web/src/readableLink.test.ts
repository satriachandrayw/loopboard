import { expect, it } from 'vitest'
import { epicHref, taskHref } from './format'
import { parseRoute, redirectFor } from './nav'
import { titleWords } from './readableLink'

it.each([
  ['Fix the upload page', 'fix-the-upload-page'],
  ['Perbaiki halaman unggah: tombol “Simpan” tidak jalan (iPad)', 'perbaiki-halaman-unggah-tombol-simpan-tidak-jalan-ipad'],
  ["Don't ask twice — Jum'at & Sabtu", 'dont-ask-twice-jumat-sabtu'],
  ['Harga Rp 1.500.000/bulan → 50% off?', 'harga-rp-1500000-bulan-50-off'],
  ['Café résumé #7 <script>', 'cafe-resume-7-script'],
  ['../../admin?x=1&y=%2F#top', 'admin-x-1-y-2f-top'],
  ['修复 login 🔥', 'login'],
  ['修复登录', ''],
  ['  ', ''],
  ['x'.repeat(80), 'x'.repeat(60)],
  ['Perbaiki tombol Simpan besar yang tidak jalan di iPad lama', 'perbaiki-tombol-simpan-besar-yang-tidak-jalan'],
  ['What it is for', 'what-it-is-for'],
])('writes %s as %s', (title, words) => {
  expect(titleWords(title)).toBe(words)
  expect(words).toMatch(/^([a-z0-9]+(-[a-z0-9]+)*)?$/)
})

it('puts the words after the key, and leaves the old form without a title', () => {
  expect(taskHref('DEMO-3', 'Fix the page')).toBe('#/task/DEMO-3/fix-the-page')
  expect(epicHref('DEMO-E1', 'Uploads')).toBe('#/epic/DEMO-E1/uploads')
  expect(taskHref('DEMO-3')).toBe('#/task/DEMO-3')
  expect(taskHref('DEMO-3', '修复')).toBe('#/task/DEMO-3')
})

it('opens by the key alone: old, changed, cut or broken words', () => {
  for (const tail of ['', '/', '/fix-the-page', '/an-older-title', '/fix-th', '/a/b/c', '/%E0%A4', '/words).']) {
    expect(redirectFor(`#/task/DEMO-3${tail}`)).toBeNull()
    expect(parseRoute(`#/task/DEMO-3${tail}`, '')).toMatchObject({ screen: 'task', key: 'DEMO-3' })
    expect(parseRoute(`#/epic/DEMO-E1${tail}`, '')).toMatchObject({ screen: 'epic', key: 'DEMO-E1' })
  }
})
