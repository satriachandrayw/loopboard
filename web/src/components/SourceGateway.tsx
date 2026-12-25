import { useState } from 'react'
import { ApiError, apiPost } from '../api'
import { exactTime, sinceTime } from '../sources'
import type { GatewaySource, SetAside } from '../types'

const SHOWN = 3 // rows shown before "Show all"
const LATE = 300 // seconds a message may wait before the page says so

const count = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`
const path = (source: string, what: string) => `/api/ingest/gateway/${encodeURIComponent(source)}/${what}`
const WHAT: Record<string, string> = { listing: 'A full list', 'run.report': 'A run report' }
const nameOf = (a: SetAside) => a.title ?? a.record ?? WHAT[a.type ?? ''] ?? 'A message without an id'

function AsideRow({ source, a, now, reload }: { source: string; a: SetAside; now: number; reload: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<string | null>(null)
  const retry = async () => {
    setBusy(true)
    setSaid(null)
    try {
      const got = await apiPost<{ state: string }>(path(source, 'retry'), { id: a.id })
      if (got.state === 'aside') setSaid('Tried again. It still can’t be used.')
      else if (got.state === 'waiting') setSaid('Sent again. The board has not answered yet.')
      await reload()
    } catch (e) {
      // 409: it is not set aside any more, and the fresh list shows that.
      setSaid(e instanceof ApiError && e.status === 409 ? null : 'No answer. Check the list again in a minute.')
      await reload()
    }
    setBusy(false)
  }
  return (
    <li>
      <div className="src-what">
        <b>{nameOf(a)}</b>
        <span className="src-meta">
          {a.title && a.record ? `${a.record} · ` : ''}since <time dateTime={new Date(a.at * 1000).toISOString()} title={exactTime(a.at)}>{sinceTime(a.at, now)}</time>
        </span>
        <span className="src-why">{a.reason}</span>
        {said && <span className="src-said" role="status">{said}</span>}
      </div>
      <button type="button" className="btn g" disabled={busy} aria-label={`Try again: ${nameOf(a)}`} onClick={() => void retry()}>
        {busy ? 'Trying…' : 'Try again'}
      </button>
    </li>
  )
}

function Aside({ g, now, reload }: { g: GatewaySource; now: number; reload: () => Promise<void> }) {
  const [all, setAll] = useState(false)
  if (!g.set_aside_total) return null
  const more = g.set_aside_total - g.set_aside.length
  return (
    <div className="src-gate">
      <p><b>{`${count(g.set_aside_total, 'record')} set aside`}</b> The board can’t use {g.set_aside_total === 1 ? 'it' : 'them'} as sent. A newer version from the source clears this by itself.</p>
      <ul>
        {(all ? g.set_aside : g.set_aside.slice(0, SHOWN)).map((a) => <AsideRow key={a.id} source={g.name} a={a} now={now} reload={reload} />)}
        {all && more > 0 && <li><span className="src-meta">{`and ${more} more, not listed`}</span></li>}
      </ul>
      {!all && g.set_aside.length > SHOWN && (
        <button type="button" className="chip" onClick={() => setAll(true)}>{`Show all ${g.set_aside_total}`}</button>
      )}
    </div>
  )
}

function Held({ g, reload }: { g: GatewaySource; reload: () => Promise<void> }) {
  const [all, setAll] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const h = g.held
  if (!h) return null
  const decide = async (action: 'close' | 'keep') => {
    setBusy(true)
    setError(null)
    try {
      await apiPost(path(g.name, 'held'), { code: h.code, action })
    } catch (e) {
      setError(e instanceof ApiError && e.status === 409
        ? 'Nothing was closed: the list changed in the meantime. Check the records and choose again.'
        : 'No answer. Check here again in a minute before you choose.')
    }
    await reload()
    setBusy(false)
  }
  const ids = all ? h.ids : h.ids.slice(0, SHOWN)
  const more = h.records - ids.length
  return (
    <div className="src-gate">
      <p><b>{`${h.records} of ${count(h.open_records, 'open record')} missing at the source`}</b> The source’s latest full list no longer has them. That is a lot at once, so nothing is closed until someone checks.</p>
      <p className="src-ids">
        {ids.join(', ')}
        {more > 0 && (all ? ` and ${more} more` : <> <button type="button" className="chip" onClick={() => setAll(true)}>{`and ${more} more`}</button></>)}
      </p>
      <div className="btns">
        <button type="button" className="btn danger" disabled={busy} onClick={() => void decide('close')}>{`Close ${count(h.records, 'record')}`}</button>
        <button type="button" className="btn g" disabled={busy} onClick={() => void decide('keep')}>{h.records === 1 ? 'Keep it open' : 'Keep them open'}</button>
      </div>
      {error && <p className="src-said" role="alert">{error}</p>}
    </div>
  )
}

// What waits at the gateway for this source. Nothing at all while there is no gateway or nothing waits.
export default function SourceGateway({ g, now, reload }: { g: GatewaySource; now: number; reload: () => Promise<void> }) {
  return (
    <>
      {g.waiting > 0 && g.waiting_since != null && now - g.waiting_since > LATE && (
        <p className="src-failed">{`${count(g.waiting, 'change')} not on the board yet, the oldest since ${sinceTime(g.waiting_since, now)}. ${g.waiting === 1 ? 'It is' : 'They are'} stored and will arrive by ${g.waiting === 1 ? 'itself' : 'themselves'}.`}</p>
      )}
      <Held g={g} reload={reload} />
      <Aside g={g} now={now} reload={reload} />
    </>
  )
}
