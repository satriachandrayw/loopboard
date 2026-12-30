import type { ReactNode } from 'react'
import { TriangleAlert } from 'lucide-react'
import TokenPrompt from '../../components/TokenPrompt'
import { navHref } from '../../nav'
import { sinceTime } from '../../sources'
import { usePluginReport } from '../usePluginReport'
import type { PluginReport } from '../usePluginReport'
import { countedUntil, LEVEL, machineNote, machineState, minutesFrom, missingLine, runningMissing, seconds, span, summary, view,
  waitingMissing, waitsTitle, webAddress } from './words'
import type { Count, Missing, Row, SandboxReport } from './words'
import './page.css'

interface Shown { madeAt: number; now: number; old: boolean; taskOf: (r: Row) => string | undefined }

function Title({ row, taskKey }: { row: Row; taskKey?: string }) {
  const text = row.title || 'No title'
  const url = webAddress(row.url)
  if (taskKey) return <a className="sx-t" href={navHref({ screen: 'task', key: taskKey })}>{text}</a>
  if (url) return <a className="sx-t" href={url} target="_blank" rel="noopener noreferrer">{`${text}\u00a0↗`}</a>
  return <span className="sx-t">{text}</span>
}

// One job. In an old report only the clock time shows: how long it runs or waits is not known any more.
function JobRow({ row, at, place, machine, level }: { row: Row; at: Shown; place?: number; machine?: string; level?: string }) {
  const key = at.taskOf(row)
  const since = `since ${sinceTime(seconds(row.since), at.now)}`
  return (
    <li className="sx-r">
      {place !== undefined && <span className="sx-n">{place}</span>}
      <div className="sx-m">
        <Title row={row} taskKey={key} />
        <p className="sx-s">
          {machine && <span className="sx-on">{machine}</span>}
          {key && <a className="key" href={navHref({ screen: 'task', key })}>{key}</a>}
          {level && <span>{level}</span>}
          {row.by && <span>{row.by}</span>}
        </p>
      </div>
      <div className="sx-w">
        {at.old ? <b>{since}</b> : <><b>{span(minutesFrom(row.since, at.madeAt))}</b><span>{since}</span></>}
      </div>
    </li>
  )
}

function Box({ area, title, n, children }: { area: string; title: string; n?: number; children: ReactNode }) {
  return (
    <section className={`blist-g sx-${area}`} aria-label={title}>
      <h2 className="blist-h">{title}{n !== undefined && <> <span className="count">{n}</span></>}</h2>
      {children}
    </section>
  )
}

// `calm`: a part that was never read is not known yet, which is no breakdown; the first line still says it in red.
const Fail = ({ children, calm }: { children: string; calm?: boolean }) => <p className={`sx-fail${calm ? ' sx-calm' : ''}`}><TriangleAlert aria-hidden="true" />{children}</p>
const None = ({ children }: { children: string }) => <p className="sx-none">{children}</p>

function Waits({ today, madeAt }: { today: SandboxReport['today']; madeAt: number }) {
  const rows: [string, Count][] = []
  if (today.agents) rows.push(['Agents', today.agents])
  if (today.ci) rows.push(['CI jobs', today.ci])
  if (!rows.length) return <None>Not counted yet.</None>
  const minutes = (m?: number) => m === undefined ? '–' : span(m)
  return (
    <>
      <table className="sx-tab">
        <thead><tr><td /><th scope="col">Usual</th><th scope="col">Longest</th><th scope="col">Started</th></tr></thead>
        <tbody>
          {rows.map(([name, c]) => {
            const until = countedUntil(c, madeAt)
            return (
              <tr key={name}>
                <th scope="row">{name}{until && <> <small>{until}</small></>}</th>
                <td>{minutes(c.typical_minutes)}</td><td>{minutes(c.longest_minutes)}</td><td>{c.started}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="sx-hint sx-foot">Usual: half waited less, half waited longer.</p>
    </>
  )
}

const Frame = ({ children, head, side }: { children?: ReactNode; head?: ReactNode; side?: ReactNode }) => (
  <main className="screen sx">
    <div className="sx-in">
      <div className="sx-top"><div><h1 className="t">Sandboxes</h1>{head}</div>{side}</div>
      {children}
    </div>
  </main>
)

const RETRY = 'The newest report could not be loaded. Trying again.'

function Report({ data, now, old, stuck }: { data: PluginReport<SandboxReport>; now: number; old: boolean; stuck: boolean }) {
  const { report, made_at: madeAt } = data
  const v = view(report)
  const keys = new Map(data.tasks.map((t) => [`${t.source} ${t.id}`, t.key]))
  const at: Shown = { madeAt, now, old, taskOf: (r) => r.record && keys.get(`${r.record.source} ${r.record.id}`) }
  const made = sinceTime(madeAt, now)
  const then = old ? ` at ${made}` : ''
  const age = Math.floor((now - madeAt) / 60)
  const gone = (part: Missing['part']) => v.missing.find((m) => m.part === part)
  const said = summary(report, v, madeAt, old)
  const red = missingLine(v.missing, old).join(' ')
  const agentsGone = gone('agents')
  const ciGone = gone('ci')
  return (
    <Frame
      head={<p className="sx-sum">{said}{said && red && ' '}{red && <b className="sx-red">{red}</b>}</p>}
      side={!old && <p className="sx-upd">{`Updated ${age < 1 ? 'just now' : `${span(age)} ago`}, at ${made}`}</p>}>
      {old && (
        <div className="quiet-bar" role="status">
          <TriangleAlert aria-hidden="true" />
          <div><p><b>{`No update for ${span(age)}.`}</b>{` This is how it was at ${made}, not how it is now. ${stuck ? RETRY
            : 'The home server that sends it may be off.'}`}</p></div>
        </div>
      )}
      {stuck && !old && <Fail>{RETRY}</Fail>}
      <div className="sx-cols">
        <div className="sx-l">
          <Box area="a" title={old ? `Ran${then}` : 'Runs now'} n={v.missing.length ? undefined : v.work.length}>
            {v.work.length > 0 && <ul>{v.work.map((r, i) => <JobRow key={i} row={r} at={at} machine={r.machine} />)}</ul>}
            {!v.work.length && !v.missing.length && <None>{old ? 'No job ran.' : 'No job runs.'}</None>}
            {v.missing.map((m) => <Fail key={m.part} calm={m.since === null}>{runningMissing(m, now)}</Fail>)}
          </Box>
          <Box area="d" title={`Machines${then}`}>
            {report.machines.length ? (
              <ul>{report.machines.map((m, i) => (
                <li className="sx-r" key={i}>
                  <div className="sx-m"><span className="sx-t">{m.name}</span><p className="sx-s">{machineNote(m, v)}</p></div>
                  <div className="sx-w"><b>{machineState(m, v)}</b></div>
                </li>
              ))}</ul>
            ) : <None>No machine is listed.</None>}
          </Box>
        </div>
        <div className="sx-l">
          <Box area="b" title={`Agents waiting${then}`} n={v.agents?.length}>
            {agentsGone ? <Fail calm={agentsGone.since === null}>{waitingMissing(agentsGone, now)}</Fail> : v.agents?.length ? (
              <>
                <p className="sx-hint">The top one starts first. A fix for something live goes before pull requests, then new work, then drafts.</p>
                <ul>{v.agents.map((r, i) => <JobRow key={i} row={r} at={at} place={i + 1} level={LEVEL[r.level]} />)}</ul>
              </>
            ) : <None>{old ? 'No agent waited.' : 'No agent waits.'}</None>}
          </Box>
          <Box area="c" title={`CI jobs waiting${then}`} n={v.ci?.length}>
            {ciGone ? <Fail calm={ciGone.since === null}>{waitingMissing(ciGone, now)}</Fail> : v.ci?.length
              ? <ul>{v.ci.map((r, i) => <JobRow key={i} row={r} at={at} />)}</ul>
              : <None>{old ? 'No CI job waited.' : 'No CI job waits.'}</None>}
          </Box>
          <Box area="e" title={waitsTitle(madeAt, now)}><Waits today={report.today} madeAt={madeAt} /></Box>
        </div>
      </div>
    </Frame>
  )
}

export default function Page() {
  const r = usePluginReport<SandboxReport>('sandboxes')
  if (r.state === 'shown') return <Report data={r.data} now={r.now} old={r.old} stuck={r.stuck} />
  if (r.state === 'signed_out') return <TokenPrompt onSaved={() => void r.reload()} />
  const words: Record<typeof r.state, ReactNode> = {
    loading: 'Loading…',
    none: 'No report has arrived yet, so nothing is known about the machines. The home server sends one every few minutes; if none comes, look at the script that sends it.',
    failed: <span className="sx-red">The report could not be loaded. Trying again.</span>,
    off: 'This page is switched off.',
  }
  return <Frame head={<p className="sx-sum">{words[r.state]}</p>} />
}
