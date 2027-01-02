import { useState, type ReactNode } from 'react'
import { ArrowLeft, ArrowUpRight, ChevronDown, ChevronRight } from 'lucide-react'
import ProjectBar from '../components/ProjectBar'
import { AllNext, ProjectSwitches, SwitchCounts, SwitchSub } from '../components/Switches'
import TokenPrompt from '../components/TokenPrompt'
import { nowSeconds, taskHref } from '../format'
import { projectBadgeColor } from '../labelColor'
import { navHref } from '../nav'
import { byStage, days, isLost, nothing, repoName, restText, tag, waitsText, why } from '../notLive'
import { useRoute } from '../project'
import { shortDate } from '../status'
import type { NotLiveProject, NotLivePull, NotLiveRelease, NotLiveResponse } from '../types'
import { useApi } from '../useApi'
import { useWideRoot } from '../useWideRoot'
import './projectStatus.css'
import './notLive.css'

const ageText = (p: NotLivePull, now: number) => {
  const d = days(p.at, now)
  return p.state === 'merged' ? (d === 'today' ? d : `${d} ago`) : d === 'today' ? 'opened today' : `open ${d}`
}

function Pull({ p, project, now, note }: { p: NotLivePull; project: string; now: number; note?: string | null }) {
  const t = tag(p)
  const elsewhere = p.task && p.task.project_key !== project
  return (
    <li className={`nl-row${t ? ' nl-tagged' : ''}`}>
      <div className="nl-main">
        {p.url ? <a className="nl-title" href={p.url} target="_blank" rel="noopener noreferrer">{p.title}<ArrowUpRight aria-hidden="true" /></a> : <span className="nl-title">{p.title}</span>}
        <p className="nl-meta">
          <span>{p.number}</span>
          {p.task && <a href={taskHref(p.task.key)} title={p.task.title}>{elsewhere ? `${p.task.key}, in another project` : p.task.key}</a>}
          {note && <span>{note}</span>}
        </p>
      </div>
      {t && <span className={`nl-tag nl-${t.tone}`}>{t.word}</span>}
      <time className="nl-age" dateTime={new Date(p.at * 1000).toISOString()} title={`${p.state === 'merged' ? 'Merged' : 'Opened'} ${shortDate(p.at)}`}>{ageText(p, now)}</time>
    </li>
  )
}

function Stage({ title, n, sub, children }: { title: string; n: number; sub?: string; children: ReactNode }) {
  return (
    <section className="sp-sec" aria-label={title}>
      <h2 className="sp-lbl">{`${title} · ${n}`}</h2>
      {sub && <p className="nl-sub">{sub}</p>}
      {children}
    </section>
  )
}

const Rows = ({ rows, project, now, note }: { rows: NotLivePull[]; project: string; now: number; note?: (p: NotLivePull) => string | null }) => (
  <ul className="sp-panel nl-list">{rows.map((p) => <Pull key={p.ref} p={p} project={project} now={now} note={note?.(p)} />)}</ul>
)

function Release({ r, project, now }: { r: NotLiveRelease; project: string; now: number }) {
  const t = tag(r)
  return (
    <div className="sp-panel nl-release">
      <div className="nl-rhead">
        <div className="nl-main">
          {r.url ? <a className="nl-title" href={r.url} target="_blank" rel="noopener noreferrer">{r.title}<ArrowUpRight aria-hidden="true" /></a> : <span className="nl-title">{r.title}</span>}
          <p className="nl-meta"><span>{`Release ${r.number}`}</span><span>{`opened ${shortDate(r.at)}`}</span></p>
        </div>
        {t && <span className={`nl-tag nl-${t.tone}`}>{t.word}</span>}
      </div>
      {r.merged.length ? <ul className="nl-list">{r.merged.map((p) => <Pull key={p.ref} p={p} project={project} now={now} />)}</ul>
        : <p className="sp-empty">Nothing in it changes the app for users</p>}
    </div>
  )
}

function Apart({ rows, project, now }: { rows: NotLivePull[]; project: string; now: number }) {
  const [open, setOpen] = useState(false)
  const Chev = open ? ChevronDown : ChevronRight
  return (
    <section className="sp-sec" aria-label="Not in the count">
      <h2 className="sp-lbl">{`Not in the count · ${rows.length}`}</h2>
      <div className="sp-panel">
        <button type="button" className="sp-fbtn nl-fold" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className="sp-fname">{`${rows.length} with no change for users`}<span className="sp-sub">Tests, docs, and the live branch merged back</span></span>
          <Chev className="sp-chev" aria-hidden="true" />
        </button>
        {open && <ul className="nl-list nl-under">{rows.map((p) => <Pull key={p.ref} p={p} project={project} now={now} note={why(p.why)} />)}</ul>}
      </div>
    </section>
  )
}

// One project: its stages in the order in which work goes live, last one first.
function OneProject({ p, now, wide }: { p: NotLiveProject; now: number; wide: boolean }) {
  const repos = p.repos ?? []
  const all = <T,>(get: (r: (typeof repos)[number]) => T[]) => repos.flatMap(get)
  const byAge = (rows: NotLivePull[]) => rows.sort((a, b) => a.at - b.at)
  const name = Object.fromEntries(repos.flatMap((r) => [...r.merged, ...r.open, ...r.apart].map((x) => [x.ref, repoName(r)])))
  const inRepo = repos.length > 1 ? (x: NotLivePull) => name[x.ref] ?? null : undefined
  const releases = all((r) => r.releases)
  const merged = byAge(all((r) => r.merged))
  const open = byStage(all((r) => r.open))
  const lost = byAge(all((r) => r.apart.filter(isLost)))
  const apart = byAge(all((r) => r.apart.filter((x) => !isLost(x))))
  const row = { project: p.key, now }
  const waits = (
    <>
      {releases.length > 0 && (
        <Stage title="In an open release" n={p.in_release}>{releases.map((r) => <Release key={r.ref} r={r} {...row} />)}</Stage>
      )}
      {merged.length > 0 && <Stage title="Merged, waiting for a release" n={merged.length} sub={merged.length > 1 ? 'Oldest first' : undefined}><Rows rows={merged} note={inRepo} {...row} /></Stage>}
      {!releases.length && !merged.length && (
        <section className="sp-sec" aria-label="Merged, waiting for a release">
          <h2 className="sp-lbl">Merged, waiting for a release</h2>
          <p className="sp-panel sp-empty">Everything merged is live</p>
        </section>
      )}
      {lost.length > 0 && (
        <Stage title="Merged, but not on development" n={lost.length} sub="Merged into a branch that no open or merged pull request carries on. A release will not bring these.">
          <Rows rows={lost} note={(x) => (x.base ? `into ${x.base}` : null)} {...row} />
        </Stage>
      )}
      {apart.length > 0 && <Apart rows={apart} {...row} />}
    </>
  )
  const opened = (
    <Stage title="Open pull requests" n={open.length} sub={open.length > 1 ? 'Ready to merge first' : undefined}>
      {open.length ? <Rows rows={open} note={inRepo} {...row} /> : <p className="sp-panel sp-empty">No open pull requests</p>}
    </Stage>
  )
  return wide ? <div className="sp-cols wide"><div className="sp-col">{waits}</div><div className="sp-col">{opened}</div></div>
    : <div className="sp-cols">{waits}{opened}</div>
}

function ProjectRow({ p, now }: { p: NotLiveProject; now: number }) {
  const rest = restText(p)
  return (
    <li>
      <a className="nl-proj" href={navHref({ screen: 'not-live', project: p.key })}>
        <span className="pk-badge" style={{ background: projectBadgeColor(p.key) }} aria-hidden="true">{p.name[0]}</span>
        <span className="nl-pname">{p.name}{rest && <span className="sp-sub">{rest}</span>}</span>
        <span className="nl-num">
          {p.waiting > 0 ? <><b>{p.waiting}</b>{' waiting'}</> : 'none waiting'}
          <span className="sp-sub">{p.since !== null ? <b>{`oldest ${days(p.since, now)}`}</b> : ' '}</span>
        </span>
        <span className="nl-num nl-open">
          {p.open > 0 ? <><b>{p.open}</b>{' open'}</> : 'none open'}
          <span className="sp-sub">{p.open_since !== null ? `oldest ${days(p.open_since, now)}` : ' '}</span>
        </span>
        <ChevronRight className="sp-chev" aria-hidden="true" />
      </a>
    </li>
  )
}

// A project when some repo sends its switches (loopboard#136): their counts stand before those of the pull requests.
function SwitchProjectRow({ p, now }: { p: NotLiveProject; now: number }) {
  return (
    <li>
      <a className="nl-proj sw-proj" href={navHref({ screen: 'not-live', project: p.key })}>
        <span className="pk-badge" style={{ background: projectBadgeColor(p.key) }} aria-hidden="true">{p.name[0]}</span>
        <span className="nl-pname">{p.name}<SwitchSub s={p.switches} now={now} rest={restText(p)} /></span>
        <SwitchCounts s={p.switches} now={now} />
        <span className="nl-num sw-c1">
          {p.waiting > 0 ? <><b>{p.waiting}</b>{p.waiting === 1 ? ' PR waiting' : ' PRs waiting'}</> : 'no PRs waiting'}
          <span className="sp-sub">{p.since !== null ? <b>{`oldest ${days(p.since, now)}`}</b> : ' '}</span>
        </span>
        <span className="nl-num sw-c2">
          {p.open > 0 ? <><b>{p.open}</b>{p.open === 1 ? ' PR open' : ' PRs open'}</> : 'no PRs open'}
          <span className="sp-sub">{p.open_since !== null ? `oldest ${days(p.open_since, now)}` : ' '}</span>
        </span>
        <ChevronRight className="sp-chev" aria-hidden="true" />
      </a>
    </li>
  )
}

// Those with a list first; then the others, under the words that nobody knows what is off there.
function AllWithSwitches({ projects, now }: { projects: NotLiveProject[]; now: number }) {
  const listed = projects.filter((p) => p.switches)
  const rest = projects.filter((p) => !p.switches)
  const none = rest.filter(nothing)
  return (
    <ul className="sp-panel nl-projects sw-list">
      {listed.map((p) => <SwitchProjectRow key={p.key} p={p} now={now} />)}
      {rest.length > 0 && <li className="sw-band"><b>No list of switches yet.</b> Something may be switched off or in a test here; only pull requests are known.</li>}
      {rest.filter((p) => !nothing(p)).map((p) => <SwitchProjectRow key={p.key} p={p} now={now} />)}
      {none.length > 0 && <li className="sw-rest">{`No pull requests waiting or open: ${none.map((p) => p.name).join(', ')}`}</li>}
    </ul>
  )
}

function AllProjects({ projects, now }: { projects: NotLiveProject[]; now: number }) {
  const some = projects.filter((p) => !nothing(p))
  const none = projects.filter(nothing)
  return (
    <>
      {some.length > 0 && <ul className="sp-panel nl-projects">{some.map((p) => <ProjectRow key={p.key} p={p} now={now} />)}</ul>}
      {none.length > 0 && <p className="nl-none">{`Everything is live, and nothing is open: ${none.map((p) => p.name).join(', ')}`}</p>}
    </>
  )
}

// What is not on the live branch yet (GitHub issue #119): every project with its numbers, or one project in stages.
export default function NotLive() {
  const { project } = useRoute()
  const [root, setRoot] = useState<HTMLElement | null>(null)
  const wide = useWideRoot(root)
  const { data, needsAuth, error, load } = useApi<NotLiveResponse>(
    project ? `/api/not-live?project=${encodeURIComponent(project)}` : '/api/not-live?rows=false', 'Could not load what is not live yet.')
  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const now = nowSeconds()
  const projects = Array.isArray(data?.projects) ? data.projects : null
  const one = project ? projects?.find((p) => p.key === project) : undefined
  const waiting = one ? one.waiting : data?.waiting ?? 0
  const since = one ? one.since : projects?.reduce<number | null>((a, p) => (p.since !== null && (a === null || p.since < a) ? p.since : a), null)
  const switches = projects?.some((p) => p.switches !== undefined) ?? false // no repo sends a list: the page is as it was before them
  const headline = projects && (
    <p className="sp-head" data-testid="not-live-headline">
      {waiting ? <><b>{waitsText(waiting, one ? one.in_release : projects.reduce((a, p) => a + p.in_release, 0))}</b>{since != null && <span className="sp-mute">{`. Oldest: ${shortDate(since)}, ${days(since, now)}`}</span>}</> : 'Nothing merged waits for a release'}
    </p>
  )
  const note = data?.tracked === false && <p className="nl-sub" role="note">Older pull requests may be missing: the GitHub sync does not report releases yet.</p>
  return (
    <main className={`screen status-page not-live${switches ? ' with-switches' : ''}`} ref={setRoot}>
      {project && <ProjectBar project={project} name={one?.name} screen="not-live" />}
      <div className="sp-body">
        {project && <a className="nl-all" href={navHref({ screen: 'not-live' })}><ArrowLeft aria-hidden="true" />Not live yet, all projects</a>}
        <h1 className="sp-title">{project ? `${one?.name ?? project}: not live yet` : 'Not live yet'}</h1>
        {error && <p className="error" role="alert">{error}</p>}
        {one && switches ? <ProjectSwitches p={one} now={now}>{headline}{note}<OneProject p={one} now={now} wide={wide} /></ProjectSwitches> : (
          <>
            {!project && projects && switches && <AllNext projects={projects} now={now} />}
            {headline}
            {note}
            {one && <OneProject p={one} now={now} wide={wide} />}
            {!project && projects && (switches ? <AllWithSwitches projects={projects} now={now} /> : <AllProjects projects={projects} now={now} />)}
          </>
        )}
      </div>
    </main>
  )
}
