import { useEffect, useState } from 'react'
import { apiGet } from './api'

// Where a Telegram topic's link starts (Worker var TELEGRAM_TOPIC_URL, read from /api/health as
// `telegram_topic_url`, e.g. https://t.me/c/<chat>). Null when unset: the "Asked in" line stays plain text.
let cached: Promise<string | null> | null = null

export function topicUrlBase(): Promise<string | null> {
  if (!cached) {
    cached = apiGet<{ telegram_topic_url?: unknown }>('/api/health')
      .then((h) => {
        const v = typeof h?.telegram_topic_url === 'string' ? h.telegram_topic_url.trim().replace(/\/+$/, '') : ''
        return /^https:\/\/[^\s?#]+$/.test(v) ? v : null
      })
      .catch(() => {
        cached = null // a failed read retries on the next call
        return null
      })
  }
  return cached
}

export function resetTopicUrl(): void {
  cached = null
}

// The link of a Telegram topic (its thread id), or null without a base or a topic.
export function topicHref(base: string | null, topic: string | null | undefined): string | null {
  return base && topic && /^\d+$/.test(topic) ? `${base}/${topic}` : null
}

// `on` false makes no read: only a line that names a Telegram topic asks for the base.
export function useTopicUrlBase(on: boolean): string | null {
  const [base, setBase] = useState<string | null>(null)
  useEffect(() => {
    if (!on) return
    let live = true
    void topicUrlBase().then((v) => { if (live) setBase(v) })
    return () => { live = false }
  }, [on])
  return on ? base : null
}
