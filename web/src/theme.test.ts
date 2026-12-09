import { render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Card from './components/Card'
import { epicCard } from './test/api'
import { getTheme, initTheme, setTheme } from './theme'

function media(dark: boolean) {
  let cb: (() => void) | null = null
  const m = {
    matches: dark, media: '', addEventListener: (_: string, f: () => void) => { cb = f }, removeEventListener() {},
    addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false,
  }
  vi.stubGlobal('matchMedia', () => m)
  return { flip: (v: boolean) => { m.matches = v; cb?.() } }
}

describe('theme', () => {
  beforeEach(() => document.documentElement.classList.remove('dark'))

  it('test_theme_follows_system', () => {
    const mm = media(true)
    initTheme()
    expect(getTheme()).toBe('system')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    mm.flip(false)
    expect(document.documentElement.classList.contains('dark')).toBe(false)
  })

  it('test_theme_toggle_persists', () => {
    media(true)
    setTheme('light')
    expect(document.documentElement.classList.contains('dark')).toBe(false)
    expect(localStorage.getItem('loopboard.theme')).toBe('light')
    setTheme('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
  })

  it('test_you_token_marks_owner_waiting', () => {
    const card = epicCard(1, 'in_progress', { waiting_on: 'human:owner' })
    render(createElement(Card, { card, nowSeconds: 100, onMove: () => {} }))
    expect(screen.getByText(/^you/).className).toContain('text-you')
  })
})
