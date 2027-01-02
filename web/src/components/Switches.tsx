import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ChevronDown, ChevronRight, TriangleAlert } from 'lucide-react'
import {
  allOverdue, cap, clock, count, dayWord, failed, firstYours, forAgent, forWhom, known, low, noWord, plainDay, problems, readText, redWord, sentence, sinceText,
  switchHref, switchInHash, whenText,
} from '../switches'
import { useHash } from '../project'
import type { NotLiveProject, SwitchBrief, SwitchGroup, SwitchRow, Switches } from '../types'
import SwitchSheet, { CopyButton, Ring } from './SwitchSheet'
import './switches.css'

type Open = (id: string) => void
const PULLS = 'pulls'

// Which switch is open, kept in the address so that Back closes it and a link can open one. The screen follows the tap at
// once; the address follows as soon as the browser is done with an earlier Back.
function useOpenSwitch(): [string | null, Open, () => void] {
  const hash = useHash()
  const [id, setId] = useState(() => switchInHash(window.location.hash))
  const nav = useRef({ pushed: false, going: false, want: null as string | null, hash })
  const put = (next: string) => {
    nav.current.pushed = true
    window.location.hash = `${window.location.hash.replace(/&switch=[^&]*/, '')}&switch=${encodeURIComponent(next)}`
  }
  useEffect(() => {
    const n = nav.current
    if (n.hash === hash) return
    n.hash = hash
    if (!n.going) return setId(switchInHash(hash))
    n.going = false
    if (n.want) put(n.want)
    n.want = null
  }, [hash])
  const open = useCallback((next: string) => {
    setId(next)
    if (nav.current.going) nav.current.want = next
    else put(next)
  }, [])
  const close = useCallback(() => {
    const n = nav.current
    setId(null)
    n.want = null
    if (n.going) return
    if (n.pushed) {
      n.pushed = false
      n.going = true
      window.history.back()
    } else if (switchInHash(window.location.hash)) window.location.replace(window.location.hash.replace(/&switch=[^&]*/, ''))
  }, [])
  return [id, open, close]
}

// Brings a part to the top at once, and marks it for a moment: on a wide screen it may be in view already.
function jump(to: string, block: ScrollLogicalPosition = 'start') {
  const el = document.querySelector<HTMLElement>(`[data-part="${CSS.escape(to)}"]`)
  if (!el) return
  el.scrollIntoView?.({ block })
  el.focus({ preventScroll: true })
  el.setAttribute('data-hit', '')
  setTimeout(() => el.removeAttribute('data-hit'), 1200)
}


function DateCell({ r, now }: { r: SwitchRow; now: number }) {
  if (r.group === 'cleanup') return <span className="sw-date sw-undated"><b>{r.ended ? plainDay(r.ended, now) : 'No date'}</b></span>
  if (!r.due) return <span className="sw-date sw-undated"><b>{r.on_hold ? 'On hold' : 'No date'}</b></span>
  const time = clock(r.due)
  const what = r.due_is !== 'next' ? r.due_is : r.group === 'stopped' ? 'next step' : null // not the day it comes back
  return (
    <span className={`sw-date${r.late ? ' sw-late' : ''}`}>
      <b>{dayWord(r.due, now)}</b>
      {time && <span>{time}</span>}
      {what && <span>{what}</span>}
    </span>
  )
}

function Lines({ r, now }: { r: SwitchRow; now: number }) {
  const bad = problems(r, now)
  const line = (text: ReactNode, cls = '') => <span className={`sw-line${cls}`}>{text}</span>
  if (r.group === 'cleanup') return <>{line(r.cleanup)}{r.careful && line(<><TriangleAlert aria-hidden="true" />{r.careful}</>, ' sw-red')}</>
  const nextLater = r.next && r.due_is !== 'next' ? `${cap(whenText(r.next, now))}: ` : ''
  return (
    <>
      {r.group === 'testing' && r.test && line(`${forWhom(r.test)}${r.test.start ? `, since ${sinceText(r.test.start, now)}` : ''}`, ' sw-plain')}
      {r.group === 'stopped' && r.since && line(`Stopped since ${sinceText(r.since, now)}`, ' sw-plain')}
      {r.group !== 'off' && line(r.what)}
      {r.waits_for && line(r.on_hold ? cap(r.waits_for) : `Waits for: ${low(r.waits_for)}`)}
      {r.on_hold && r.due && line('On hold')}
      {r.next_is && !r.late && line(nextLater ? `${nextLater}${low(r.next_is)}` : r.next_is, r.yours ? ' sw-you' : '')}
      {bad.map((p) => <span key={p} className="sw-line sw-red"><Ring />{p}</span>)}
      {r.forgotten && line(r.what, ' sw-clip')}
      {r.kept_at && line(`As it was ${readText(r.kept_at, now)}: its entry can’t be read now`)}
    </>
  )
}

const Row = ({ r, now, open }: { r: SwitchRow; now: number; open: Open }) => (
  <li>
    <button type="button" className="sw-row" data-part={r.id} onClick={() => open(r.id)}>
      <DateCell r={r} now={now} />
      <span className="sw-main"><span className="sw-name">{r.name}</span><Lines r={r} now={now} /></span>
      <ChevronRight className="sp-chev" aria-hidden="true" />
    </button>
  </li>
)

function Part({ id, title, n, sub, children }: { id: string; title: string; n: number; sub?: string; children: ReactNode }) {
  return (
    <section className="sp-sec sw-part" aria-label={title} data-part={id} tabIndex={-1}>
      <h2 className="sp-lbl">{`${title} · ${n}`}</h2>
      {sub && <p className="nl-sub">{sub}</p>}
      {children}
    </section>
  )
}

function LeftOver({ rows, now, open }: { rows: SwitchRow[]; now: number; open: Open }) {
  const [shown, setShown] = useState(false)
  const careful = rows.filter((r) => r.careful)
  const checked = rows.filter((r) => r.next && r.next.at > now)
  return (
    <div className="sp-panel">
      <button type="button" className="sp-fbtn nl-fold sw-fold" aria-expanded={shown} onClick={() => setShown(!shown)}>
        <span className="sp-fname">
          {`${count(rows.length, 'switch', 'switches')} to clean up`}
          <span className="sp-sub">{['Decided already; an agent can take them out of the code.', ...checked.map((r) => `Wait with “${r.name}”: it is checked ${whenText(r.next!, now)}.`)].join(' ')}</span>
          {careful.map((r) => <span key={r.id} className="sp-sub sw-red sw-warn"><TriangleAlert aria-hidden="true" /><span>{`Careful with “${r.name}”: ${low(r.careful!)}`}</span></span>)}
        </span>
        <ChevronDown className={`sp-chev${shown ? ' sw-turned' : ''}`} aria-hidden="true" />
      </button>
      {shown && (
        <>
          <div className="sw-tools"><CopyButton text={rows.map((r) => `- ${forAgent(r)}`).join('\n')}>Copy the list for an agent</CopyButton></div>
          <ul className="sw-list nl-under">{rows.map((r) => <Row key={r.id} r={r} now={now} open={open} />)}</ul>
        </>
      )}
    </div>
  )
}

// What is wrong with a list itself: never hidden, and never in place of what was last read.
function Notes({ s, now }: { s: Switches; now: number }) {
  const many = s.lists.length > 1
  const kept = s.rows?.some((r) => r.kept_at)
  return (
    <>
      {s.lists.map((l) => {
        const of = many ? ` of ${l.repo}` : ''
        if (l.state === 'failed') {
          return (
            <div key={l.repo} className="sp-panel sw-note" role="alert"><Ring />
              <span><b className="sw-red">{`The switches${of} could not be read ${readText(l.reported_at, now)}.`}</b>{` ${l.problem ? `${sentence(l.problem)} ` : ''}`}
                {l.read_at !== null ? `Below is the last good list, from ${readText(l.read_at, now)}. Anything may have changed since.` : 'No list was read before, so what is off is not known.'}</span>
            </div>
          )
        }
        if (l.silent) return <div key={l.repo} className="sp-panel sw-note" role="alert"><Ring /><span><b className="sw-red">{`No news of the switches${of} since ${readText(l.reported_at, now)}.`}</b> Anything may have changed since.</span></div>
        if (l.state === 'none') return <div key={l.repo} className="sp-panel sw-note"><span><b>{`${l.repo} has no list of switches yet.`}</b> Something may be switched off or in a test there.</span></div>
        if (l.problem) return <div key={l.repo} className="sp-panel sw-note" role="alert"><Ring /><span><b className="sw-red">{`Part of the list${of} could not be read.`}</b>{` ${sentence(l.problem)} ${kept ? 'It is shown as it last was.' : 'It is not shown below.'}`}</span></div>
        return null
      })}
    </>
  )
}

const OVERDUE_SHOWN = 2

// `old`: the list may be out of date, so this is what it said and not a promise.
function Next({ b, project, now, old, onOpen }: { b: SwitchBrief; project?: NotLiveProject; now: number; old?: boolean; onOpen?: Open }) {
  return (
    <p className="sp-head">{old ? `In that list, next for you: ${whenText(b.at, now)}.` : <b>{`Next for you: ${whenText(b.at, now)}.`}</b>}{' '}
      {project && `${project.name}, `}<Name b={b} project={project} onOpen={onOpen} />{b.next_is ? `: ${low(b.next_is)}` : ''}</p>
  )
}
function Name({ b, project, onOpen }: { b: SwitchBrief; project?: NotLiveProject; onOpen?: Open }) {
  return onOpen ? <button type="button" className="sw-inline" onClick={() => onOpen(b.id)}>{b.name}</button>
    : <a className="sw-inline" href={switchHref(project!.key, b.id)}>{b.name}</a>
}
function Overdue({ rows, now, onOpen }: { rows: { brief: SwitchBrief; project?: NotLiveProject }[]; now: number; onOpen?: Open }) {
  const more = rows.length - OVERDUE_SHOWN
  return (
    <>
      {rows.slice(0, OVERDUE_SHOWN).map(({ brief: b, project }) => (
        <p key={b.id} className="sp-head"><b className="sw-red">{`Overdue since ${whenText(b.at, now)}.`}</b>{' '}
          {project && `${project.name}, `}<Name b={b} project={project} onOpen={onOpen} />{`: ${noWord(b)}`}</p>
      ))}
      {more > 0 && <p className="sp-head sw-red">{`${more} more ${more === 1 ? 'is' : 'are'} overdue`}</p>}
    </>
  )
}

// The first lines of a project's page: what he should have had, then what comes to him next.
function Head({ s, now, open }: { s: Switches; now: number; open: Open }) {
  const old = failed(s).length > 0
  const lost = s.rows?.find((r) => r.forgotten)
  return (
    <>
      {!old && <Overdue rows={s.overdue.map((brief) => ({ brief }))} now={now} onOpen={open} />}
      {s.yours ? <Next b={s.yours} now={now} old={old} onOpen={open} /> : !old && (
        <p className="sp-head">
          <b>{`Nothing ${s.overdue.length ? 'else ' : ''}is planned for you${s.forgotten ? `, but ${count(s.forgotten, 'feature is', 'features are')} forgotten` : ''}.`}</b>
          {lost && <>{' '}<button type="button" className="sw-inline" onClick={() => jump(lost.id, 'center')}>{s.forgotten === 1 ? 'Show it' : 'Show them'}</button></>}
        </p>
      )}
    </>
  )
}

function Tile({ n, word, sub, red, to, quiet }: { n: number; word: string; sub?: string | null; red?: string | null; to: string; quiet?: boolean }) {
  return (
    <button type="button" className={`sw-tile${quiet ? ' sw-quiet' : ''}`} onClick={() => jump(to)}>
      <b>{n}</b><span className="sw-tw">{word}</span>
      <span className="sp-sub">{red ? <span className="sw-red">{red}</span> : sub}</span>
    </button>
  )
}

function Tiles({ p, s, now }: { p: NotLiveProject; s: Switches; now: number }) {
  const day = (m: Parameters<typeof whenText>[0]) => whenText({ ...m, day: true }, now)
  const ready = (p.repos ?? []).flatMap((r) => r.open).filter((x) => x.state === 'ready').length
  const main = 2 + Number(s.stopped > 0) + Number(s.starts > 0)
  return (
    <div className="sp-panel sw-tiles" data-main={main}>
      <Tile n={s.off} word="switched off" red={redWord(s, 'off')} to="off" />
      <Tile n={s.testing} word={s.testing === 1 ? 'test running' : 'tests running'} red={redWord(s, 'testing')} sub={s.result && `${s.testing > 1 ? 'first ' : ''}result ${day(s.result)}`} to="testing" />
      {s.stopped > 0 && <Tile n={s.stopped} word="stopped" red={redWord(s, 'stopped')} sub={s.stopped_since && `since ${sinceText(s.stopped_since, now)}`} to="stopped" />}
      {s.starts > 0 && <Tile n={s.starts} word={s.starts === 1 ? 'starts by itself' : 'start by themselves'} red={redWord(s, 'starts')} sub={s.starts_at && cap(day(s.starts_at))} to="starts" />}
      <Tile quiet n={p.open + p.waiting} word={p.open + p.waiting === 1 ? 'pull request' : 'pull requests'} sub={p.waiting ? `${p.waiting} to release, ${p.open} open` : ready ? `${ready} ready to merge` : p.open ? `${p.open} open` : null} to={PULLS} />
      <Tile quiet n={s.cleanup} word="left over" sub={s.careful ? `${s.careful} with a warning` : s.cleanup ? 'for an agent to clean up' : null} to="cleanup" />
    </div>
  )
}

function Groups({ s, now, open }: { s: Switches; now: number; open: Open }) {
  const of = (g: SwitchGroup) => (s.rows ?? []).filter((r) => r.group === g)
  const list = (g: SwitchGroup) => <ul className="sp-panel sw-list">{of(g).map((r) => <Row key={r.id} r={r} now={now} open={open} />)}</ul>
  const read = s.lists.flatMap((l) => (l.read_at === null ? [] : [l.read_at]))
  return (
    <>
      <div className="sw-cols">
        <div className="sp-col">
          {s.stopped > 0 && <Part id="stopped" title="Stopped for now" n={s.stopped} sub="Was live. Visitors miss it until it is back.">{list('stopped')}</Part>}
          <Part id="off" title="Switched off" n={s.off} sub={s.off ? 'Built, but visitors don’t see it.' : undefined}>{s.off ? list('off') : <p className="sp-panel sp-empty">Nothing that is built is switched off</p>}</Part>
        </div>
        <div className="sp-col">
          <Part id="testing" title="Tests running" n={s.testing}>{s.testing ? list('testing') : <p className="sp-panel sp-empty">No test is running</p>}</Part>
          {s.starts > 0 && <Part id="starts" title="Starts by itself" n={s.starts}>{list('starts')}</Part>}
          <Part id="cleanup" title="Left over" n={s.cleanup}>{s.cleanup ? <LeftOver rows={of('cleanup')} now={now} open={open} /> : <p className="sp-panel sp-empty">Nothing is left over</p>}</Part>
        </div>
      </div>
      <p className="sw-foot">
        {[s.on > 0 && `${count(s.on, 'other switch is', 'other switches are')} on for everybody.`,
          !failed(s).length && `Settings read ${readText(Math.min(...read), now)}.`, 'Names, reasons and dates are written down by hand.'].filter(Boolean).join(' ')}
      </p>
      {s.others_on > 0 && <p className="sw-foot"><b>{`${count(s.others_on, 'more setting is', 'more settings are')} on that nobody described in the list.`}</b></p>}
    </>
  )
}

// A project's switches above its pull requests (`children`).
export function ProjectSwitches({ p, now, children }: { p: NotLiveProject; now: number; children: ReactNode }) {
  const [id, open, close] = useOpenSwitch()
  const s = p.switches
  const row = s?.rows?.find((r) => r.id === id) ?? null
  const pull = row?.pull ? (p.repos ?? []).filter((r) => r.repo === row.repo)
    .flatMap((r) => [...r.merged, ...r.open, ...r.apart, ...r.releases, ...r.releases.flatMap((x) => x.merged)]).find((x) => x.number === `#${row.pull}`) : undefined
  return (
    <>
      {!s && <div className="sp-panel sw-note"><span><b>No list of switches yet.</b> Something here may be built but switched off, or in a test. This page can’t tell until an agent writes the list.</span></div>}
      {s && known(s) && !failed(s).length && <Head s={s} now={now} open={open} />}
      {s && <Notes s={s} now={now} />}
      {s && known(s) && failed(s).length > 0 && <Head s={s} now={now} open={open} />}
      {s && known(s) && <><Tiles p={p} s={s} now={now} /><Groups s={s} now={now} open={open} /></>}
      <section className="sw-pulls sw-part" aria-label="Pull requests" data-part={PULLS} tabIndex={-1}>
        <h2 className="sw-h2">Pull requests: still being built, or waiting for a release</h2>
        {children}
      </section>
      <SwitchSheet row={row} pull={pull} now={now} onClose={close} />
    </>
  )
}

// --- all projects ---

export function AllNext({ projects, now }: { projects: NotLiveProject[]; now: number }) {
  const first = firstYours(projects)
  return <><Overdue rows={allOverdue(projects)} now={now} />{first && <Next b={first.brief} project={first.project} now={now} />}</>
}

// The small line under a project's name; `rest` is what it says about pull requests.
export function SwitchSub({ s, now, rest }: { s: Switches | null | undefined; now: number; rest: string }) {
  const bits: ReactNode[] = []
  if (s && known(s) && !failed(s).length) {
    if (s.stopped) bits.push(<b key="p" className="sw-strong">{`${s.stopped} stopped for now`}</b>)
    if (s.red.stopped) bits.push(<span key="pr" className="sw-red">{redWord(s, 'stopped')}</span>)
    if (s.starts) bits.push(`${count(s.starts, 'starts by itself', 'start by themselves')}${s.starts_at ? ` ${plainDay(s.starts_at, now)}` : ''}`)
    if (s.cleanup) bits.push(`${s.cleanup} left over`)
    if (s.lists.some((l) => l.silent)) bits.push(<span key="s" className="sw-red">{`no news since ${readText(Math.min(...s.lists.map((l) => l.reported_at)), now)}`}</span>)
    else if (s.lists.some((l) => l.problem)) bits.push(<span key="b" className="sw-red">part of the list could not be read</span>)
  }
  return (
    <>
      {bits.length > 0 && <span className="sp-sub">{bits.map((b, i) => <span key={i}>{i > 0 && ' · '}{b}</span>)}</span>}
      {rest && <span className="sp-sub">{rest}</span>}
    </>
  )
}

export function SwitchCounts({ s, now }: { s: Switches | null | undefined; now: number }) {
  if (!s) return <><span className="sw-void" /><span className="sw-void" /></>
  if (failed(s).length || !known(s)) {
    const at = Math.min(...s.lists.flatMap((l) => (l.read_at === null ? [] : [l.read_at])))
    return <span className="nl-num sw-cx"><span className="sw-red"><Ring />Switches could not be read</span><span className="sp-sub">{Number.isFinite(at) ? `last list ${readText(at, now)}` : 'no list was read before'}</span></span>
  }
  const red = redWord(s, 'testing')
  return (
    <>
      <span className="nl-num sw-c1"><b>{s.off}</b>{' switched off'}<span className="sp-sub">{redWord(s, 'off') ? <span className="sw-red">{redWord(s, 'off')}</span> : ' '}</span></span>
      <span className="nl-num sw-c2"><b>{s.testing}</b>{s.testing === 1 ? ' test running' : ' tests running'}
        <span className="sp-sub">{red ? <span className="sw-red">{red}</span> : s.result ? `${s.testing > 1 ? 'first ' : ''}result ${whenText({ ...s.result, day: true }, now)}` : ' '}</span></span>
    </>
  )
}
