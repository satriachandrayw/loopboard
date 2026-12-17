import { useEffect, useState } from 'react'
import { apiGet } from './api'

// Where wiki notes open: the Obsidian vault name and the notes' folder inside it (Worker vars OBSIDIAN_VAULT and
// OBSIDIAN_PREFIX, read from /api/health). Null when no vault is set: note links stay plain text.
export interface NoteConfig { vault: string; prefix: string }

// encodeURIComponent leaves !'()* alone; encode them too, so a note named "Ann's ..." survives any link handler.
const enc = (s: string) => encodeURIComponent(s).replace(/[!'()*]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`)

// The obsidian:// deep link of a wiki-relative note path (e.g. `designs/X - Design.md`), or null without a vault.
export function obsidianHref(path: string, cfg: NoteConfig | null): string | null {
  if (!cfg || !cfg.vault || !path) return null
  const prefix = cfg.prefix.replace(/^\/+|\/+$/g, '')
  const rel = path.replace(/^\/+/, '').replace(/\.md$/i, '')
  const file = prefix ? `${prefix}/${rel}` : rel
  return `obsidian://open?vault=${enc(cfg.vault)}&file=${enc(file)}`
}

let cached: Promise<NoteConfig | null> | null = null

// One /api/health read per page load; a failed read gives null and retries on the next call.
export function noteConfig(): Promise<NoteConfig | null> {
  if (!cached) {
    cached = apiGet<{ obsidian_vault?: unknown; obsidian_prefix?: unknown }>('/api/health')
      .then((h) => {
        const vault = typeof h?.obsidian_vault === 'string' ? h.obsidian_vault.trim() : ''
        const prefix = typeof h?.obsidian_prefix === 'string' ? h.obsidian_prefix.trim() : ''
        return vault ? { vault, prefix } : null
      })
      .catch(() => {
        cached = null
        return null
      })
  }
  return cached
}

export function resetNoteConfig(): void {
  cached = null
}

export function useNoteConfig(): NoteConfig | null {
  const [cfg, setCfg] = useState<NoteConfig | null>(null)
  useEffect(() => {
    let live = true
    void noteConfig().then((v) => { if (live) setCfg(v) })
    return () => { live = false }
  }, [])
  return cfg
}
