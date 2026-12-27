import { useCallback, useState } from 'react'
import SourceGateway from '../components/SourceGateway'
import { VIA } from '../components/Via'
import TokenPrompt from '../components/TokenPrompt'
import { formatAge, nowSeconds } from '../format'
import { useLiveRefresh } from '../liveRefresh'
import { exactTime, late, sinceTime, sourceName, SOURCES_REFRESH_MS } from '../sources'
import { useApi } from '../useApi'
import type { GatewayOverview, GatewaySource, Source, SourceState } from '../types'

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
        {(all ? rows : rows.slice(0, SHOWN)).map((r) => <li key={r.id}><b>{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">{`${r.id} ↗`}</a> : r.id}</b><span>{r.reason}</span></li>)}
        {all && more > 0 && <li><span>{`and ${more} more, not listed`}</span></li>}
      </ul>
      {!all && total > SHOWN && rows.length > 0 && (
        <button type="button" className="chip" onClick={() => setAll(true)}>{`Show all ${total}`}</button>
      )}
    </div>
  )
}

const asks = (g?: GatewaySource) => !!g && (g.set_aside_total > 0 || !!g.held)

// Each source once, with what the gateway says about it. Whether it is quiet or switched off is the board's word
// (/api/sources), the same as on every other screen. One that only the gateway knows yet has a row too.
function withGateway(sources: Source[], gateway: GatewaySource[]): { s: Source; g?: GatewaySource }[] {
  const by = new Map(gateway.map((g) => [g.name, g]))
  const known = new Set(sources.map((s) => s.name))
  const all: Source[] = [...sources, ...gateway.filter((g) => !known.has(g.name)).map((g) => ({ name: g.name, route: 'gateway' as const, state: g.switched_on ? 'unknown' as const : 'off' as const }))]
  return all.map((s) => ({ s, g: by.get(s.name) }))
}

function Row({ s, g, now, reload }: { s: Source; g?: GatewaySource; now: number; reload: () => Promise<void> }) {
  // "Good" is about the source's runs. It must not stand beside something that waits for a decision.
  const word = s.state !== 'good' && s.state !== 'partly_good' && s.state !== 'unknown' ? null : asks(g) ? 'Needs a look' : g && late(g, now) ? 'Catching up' : null
  const pill = word ? <span className="pill">{word}</span> : <span className={`pill src-${s.state}`}>{STATE[s.state]}</span>
  return (
    <li className="card src-row" data-state={s.state}>
      <div className="h">
        <div className="src-name">
          <h2 className="ti">{sourceName(s.name)}</h2>
          {s.route && <span className="src-route">{s.route === 'gateway' ? VIA : s.route}</span>}
        </div>
        {pill}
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
      {g && <SourceGateway g={g} now={now} reload={reload} />}
    </li>
  )
}

export default function Sources() {
  const { data, needsAuth, error, load } = useApi<{ sources: Source[] }>('/api/sources', 'Could not load the sources.')
  const { data: gateway, load: loadGateway } = useApi<GatewayOverview>('/api/ingest/gateway', '')
  const reload = useCallback(async () => { await Promise.all([load(), loadGateway()]) }, [load, loadGateway])
  useLiveRefresh(reload, true, SOURCES_REFRESH_MS)
  if (needsAuth) return <TokenPrompt onSaved={() => void reload()} />
  const now = nowSeconds()
  // A quiet source first, then one that waits for a decision, then the rest.
  const place = ({ s, g }: { s: Source; g?: GatewaySource }) => s.state === 'quiet' ? 0 : asks(g) ? 1 : 2 + ORDER.indexOf(s.state)
  const rows = withGateway(data?.sources ?? [], gateway?.sources ?? []).sort((a, b) =>
    place(a) - place(b) || sourceName(a.s.name).localeCompare(sourceName(b.s.name)))
  return (
    <main className="screen list sources">
      <div className="top">
        <h1 className="t">Sources</h1>
        <p className="s">Where the board gets its tasks. A source is quiet after three missed runs, and at least 15 minutes.</p>
      </div>
      <div className="body">
        {error && <p className="error" role="alert">{error}</p>}
        {gateway?.connected && gateway.answers === false && (
          <p className="src-failed src-off-line">The gateway does not answer right now. Records it set aside are not shown.</p>
        )}
        {data != null && rows.length === 0 && <p className="s none">No source has a key yet.</p>}
        <ul className="rows">{rows.map(({ s, g }) => <Row key={s.name} s={s} g={g} now={now} reload={reload} />)}</ul>
      </div>
    </main>
  )
}
