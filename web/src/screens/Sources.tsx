import { useState } from 'react'
import TokenPrompt from '../components/TokenPrompt'
import { formatAge, nowSeconds } from '../format'
import { useLiveRefresh } from '../liveRefresh'
import { exactTime, sinceTime, sourceName, SOURCES_REFRESH_MS } from '../sources'
import { useApi } from '../useApi'
import type { Source, SourceState } from '../types'

const STATE: Record<SourceState, string> = {
  quiet: 'Quiet', partly_good: 'Partly good', good: 'Good', unknown: 'No report yet', off: 'Switched off',
}
const ORDER: SourceState[] = ['quiet', 'partly_good', 'good', 'unknown', 'off']
const SHOWN = 3 // skipped records shown before "Show all"

function Time({ at, now }: { at: number; now: number }) {
  return <time dateTime={new Date(at * 1000).toISOString()} title={exactTime(at)}>{sinceTime(at, now)}</time>
}

const lastRun = (s: Source) => `The last run failed${s.reason ? `: ${s.reason}` : ''}.`

function Facts({ s, now }: { s: Source; now: number }) {
  if (s.last_heard_at == null) return null
  const facts: [string, React.ReactNode][] = [
    ['Last good run', s.last_good_at == null ? 'none yet' : <Time key="good" at={s.last_good_at} now={now} />],
    ['Last heard', <Time key="heard" at={s.last_heard_at} now={now} />],
  ]
  // `Last heard` beside an old good run reads as "it is fine", so a quiet source says what was heard.
  if (s.state === 'quiet') facts[1][0] = 'Last report'
  if (s.every_minutes) facts.push(['Runs every', s.every_minutes === 1 ? '1 minute' : `${s.every_minutes} minutes`])
  if (s.records != null) facts.push(['Records', s.records.toLocaleString('en-GB')])
  return <dl className="src-facts">{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
}

function SkippedList({ s }: { s: Source }) {
  const [all, setAll] = useState(false)
  const total = s.skipped_total ?? 0
  const rows = s.skipped ?? []
  if (!total) return null
  const more = total - rows.length
  return (
    <div className="src-skipped">
      <p>{`${total} ${total === 1 ? 'record' : 'records'} skipped`}</p>
      <ul>
        {(all ? rows : rows.slice(0, SHOWN)).map((r) => <li key={r.id}><b>{r.id}</b><span>{r.reason}</span></li>)}
        {all && more > 0 && <li><span>{`and ${more} more, not listed`}</span></li>}
      </ul>
      {!all && total > SHOWN && rows.length > 0 && (
        <button type="button" className="chip" onClick={() => setAll(true)}>{`Show all ${total}`}</button>
      )}
    </div>
  )
}

function Row({ s, now }: { s: Source; now: number }) {
  return (
    <li className="card src-row" data-state={s.state}>
      <div className="h">
        <h2 className="ti">{sourceName(s.name)}</h2>
        <span className={`pill src-${s.state}`}>{STATE[s.state]}</span>
      </div>
      {s.state === 'quiet' && (
        <p className="src-failed">
          {`${s.last_good_at == null ? 'No good update yet' : `No good update for ${formatAge(now - s.last_good_at)}`}.`}
          {s.last_run === 'failed' && ` ${lastRun(s)}`}
        </p>
      )}
      <Facts s={s} now={now} />
      {s.last_run === 'failed' && s.state !== 'quiet' && s.state !== 'off' && <p className="src-failed">{lastRun(s)}</p>}
      {s.state !== 'off' && <SkippedList s={s} />}
    </li>
  )
}

export default function Sources() {
  const { data, needsAuth, error, load } = useApi<{ sources: Source[] }>('/api/sources', 'Could not load the sources.')
  useLiveRefresh(load, true, SOURCES_REFRESH_MS)
  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const now = nowSeconds()
  const rows = [...(data?.sources ?? [])].sort((a, b) =>
    ORDER.indexOf(a.state) - ORDER.indexOf(b.state) || sourceName(a.name).localeCompare(sourceName(b.name)))
  return (
    <main className="screen list sources">
      <div className="top">
        <h1 className="t">Sources</h1>
        <p className="s">Where the board gets its tasks. A source is quiet after three missed runs, and at least 15 minutes.</p>
      </div>
      <div className="body">
        {error && <p className="error" role="alert">{error}</p>}
        {data != null && rows.length === 0 && <p className="s none">No source has a key yet.</p>}
        <ul className="rows">{rows.map((s) => <Row key={s.name} s={s} now={now} />)}</ul>
      </div>
    </main>
  )
}
