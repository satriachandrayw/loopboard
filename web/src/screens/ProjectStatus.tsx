import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import ContextPanel from '../components/ContextPanel'
import ProjectBar from '../components/ProjectBar'
import TokenPrompt from '../components/TokenPrompt'
import { nowSeconds, taskHref } from '../format'
import { navHref } from '../nav'
import { useRoute } from '../project'
import { dayWords, headlineParts, keyNumber, shortDate, stuckText, waitedWords } from '../status'
import { waitWhen } from '../waitLabel'
import { days, waitsText } from '../notLive'
import { useApi } from '../useApi'
import { useWideRoot } from '../useWideRoot'
import type { ProjectStatusResponse, StatusForgotten, StatusNeed, StatusWaiting } from '../types'
import './projectStatus.css'
import './notLive.css'

function Headline({ s }: { s: ProjectStatusResponse }) {
  const p = headlineParts(s.headline)
  if (!p && s.not_live?.waiting) return <p className="sp-head" data-testid="status-headline"><b>{waitsText(s.not_live.waiting, s.not_live.in_release)}</b></p>
  if (!p) return <p className="sp-head" data-testid="status-headline">Nothing waits and nothing is forgotten</p>
  const parts = [p.moving && <b key="m">{p.moving}</b>, p.waiting && <b key="w">{p.waiting}</b>, p.you && <b key="y">{p.you}</b>,
    p.forgotten && <b key="f" className="sp-red">{p.forgotten}</b>].filter(Boolean)
  return (
    <p className="sp-head" data-testid="status-headline">
      {parts.flatMap((x, i) => (i ? [', ', x] : [x]))}
      {p.top && <span className="sp-mute">{` · ${p.top}`}</span>}
    </p>
  )
}

// One item that waits on the owner (amber: the only amber on the page), or work that claims to be in progress with
// nothing running (a red ring, no amber).
function Need({ n, now }: { n: StatusNeed; now: number }) {
  const you = n.kind === 'you'
  const meta = you ? waitedWords(n.at, now) : n.epic?.title
  const button = n.url
    ? <a className={`sp-btn${you ? ' sp-you' : ''}`} href={n.url} target="_blank" rel="noreferrer">{n.button}</a>
    : <a className={`sp-btn${you ? ' sp-you' : ''}`} href={taskHref(n.key)}>{n.button}</a>
  return (
    <article className={`sp-panel sp-need${you ? ' panel-you' : ''}`}>
      <div className="sp-need-main">
        <p className="sp-need-text">
          <span className={you ? 'sp-dot sp-you' : 'sp-ring'} aria-hidden="true" />
          {you ? n.text : stuckText(n.text, n.at)}
        </p>
        <p className="sp-meta">
          <a href={taskHref(n.key)}>{n.key}</a>
          {meta ? ` · ${meta}` : ''}
        </p>
      </div>
      {button}
    </article>
  )
}

const WAITING_SHOWN = 5

// What only waits (loopboard#134): each task, until when and who goes on then, and what it waits for. The next to go on first.
function WaitingList({ rows, now }: { rows: StatusWaiting[]; now: number }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="sp-panel">
      <ul className="sp-tasks sp-waits">
        {(open ? rows : rows.slice(0, WAITING_SHOWN)).map((t) => (
          <li key={t.key}>
            <a href={taskHref(t.key, t.summary)}>
              <span className="sp-ttext">{t.summary}</span>
              <span className={`sp-when${t.wait.state === 'overdue' ? ' sp-red' : ''}`}>{waitWhen(t.wait, now)}</span>
              <span className="sp-sub sp-what" title={t.wait.what}>{`${t.key} · ${t.wait.what}`}</span>
            </a>
          </li>
        ))}
      </ul>
      {rows.length > WAITING_SHOWN && (
        <button type="button" className="sp-more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? 'Show fewer' : `Show all ${rows.length}`}
        </button>
      )}
    </div>
  )
}

function ForgottenRow({ g }: { g: StatusForgotten }) {
  const [open, setOpen] = useState(false)
  const Chev = open ? ChevronDown : ChevronRight
  return (
    <li className="sp-frow">
      <button type="button" className="sp-fbtn" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="sp-fname">
          {g.epic ? g.epic.title : 'No epic'}
          <span className="sp-sub">{`oldest ${shortDate(g.oldest_at)}`}</span>
        </span>
        <span className="sp-label"><span className="sp-ring" aria-hidden="true" />{`${g.count} forgotten`}</span>
        <Chev className="sp-chev" aria-hidden="true" />
      </button>
      {open && (
        <ul className="sp-tasks">
          {g.tasks.map((t) => (
            <li key={t.key}>
              <a href={taskHref(t.key, t.summary)}>
                <span className="sp-ttext">{t.summary}</span>
                <span className="sp-sub">{`${t.key} · last move ${shortDate(t.last_at)}`}</span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

function Rest({ s }: { s: ProjectStatusResponse }) {
  const [open, setOpen] = useState(false)
  const project = s.project.key
  const parts = [
    s.not_started.length > 0 && (
      <button key="n" type="button" className="sp-link" aria-expanded={open} onClick={() => setOpen(!open)}>
        {`${s.not_started.length} not started`}
      </button>
    ),
    // An older server has no `not_live`; a newer one says it in its own panel.
    s.release > 0 && !s.not_live && (
      <a key="r" href={navHref({ screen: 'inbox', project, tab: 'needs' })}>{`${s.release} waiting for the release`}</a>
    ),
    s.parked_epics > 0 && (
      <a key="p" href={navHref({ screen: 'board', project })}>{`${s.parked_epics} parked epics`}</a>
    ),
    <a key="b" href={navHref({ screen: 'board', project })}>Board</a>,
  ].filter(Boolean)
  return (
    <>
      <nav className="sp-rest" aria-label="The rest">
        {parts.flatMap((x, i) => (i ? [<span key={`s${i}`} aria-hidden="true">·</span>, x] : [x]))}
      </nav>
      {open && (
        <ul className="sp-panel sp-tasks sp-started">
          {s.not_started.map((t) => (
            <li key={t.key}>
              <a href={taskHref(t.key, t.summary)}>
                <span className="sp-ttext">{t.summary}</span>
                <span className="sp-sub">{t.key}</span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

// A project's status page (docs/design-task-page-f.md, Part B): what waits on the owner, a short update of what
// moved this week, and the forgotten work per epic. Two columns when the page's own box is 840 px or wider.
export default function ProjectStatus() {
  const { project } = useRoute()
  const [root, setRoot] = useState<HTMLElement | null>(null)
  const wide = useWideRoot(root)
  const { data, needsAuth, error, load } = useApi<ProjectStatusResponse>(
    `/api/projects/${encodeURIComponent(project)}/status`, "Could not load the project's status.")
  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const s = data && data.headline ? data : null
  const now = nowSeconds()

  const needs = s && (
    <section className="sp-sec" aria-label="Needs you">
      <h2 className="sp-lbl">Needs you</h2>
      {s.needs.length ? s.needs.map((n) => <Need key={n.key} n={n} now={now} />)
        : <p className="sp-panel sp-empty">Nothing needs you</p>}
    </section>
  )
  const update = s && (
    <section className="sp-sec" aria-label="Update">
      <h2 className="sp-lbl">Update</h2>
      <div className="sp-panel">
        <h3 className="sp-panel-h">{`${dayWords(now)} · what moved this week`}</h3>
        {s.update.length ? (
          <ul className="sp-lines">
            {s.update.map((u) => (
              <li key={u.key}>
                <span className="sp-dot sp-green" aria-hidden="true" />
                <span>
                  {u.text}
                  {u.by === null && <span className="sp-note"> · no agent update</span>}{' '}
                  <a className="sp-key" href={taskHref(u.key)} aria-label={u.key}>{keyNumber(u.key)}</a>
                </span>
              </li>
            ))}
          </ul>
        ) : <p className="sp-empty">Nothing moved this week</p>}
        {s.more_moved > 0 && <p className="sp-more">{`${s.more_moved} more moved`}</p>}
      </div>
    </section>
  )
  const waiting = s && s.waiting && s.waiting.length > 0 && (
    <section className="sp-sec" aria-label="Waiting">
      <h2 className="sp-lbl">{`Waiting for a date or an event · ${s.waiting.length}`}</h2>
      <WaitingList rows={s.waiting} now={now} />
    </section>
  )
  const forgotten = s && (
    <section className="sp-sec" aria-label="Forgotten">
      <h2 className="sp-lbl">{`Forgotten · nothing moved for ${s.forget_days}+ days`}</h2>
      {s.forgotten.length ? (
        <ul className="sp-panel sp-flist">
          {s.forgotten.map((g) => <ForgottenRow key={g.epic?.key ?? '-'} g={g} />)}
        </ul>
      ) : <p className="sp-panel sp-empty">Nothing is forgotten</p>}
    </section>
  )
  const rest = s && <Rest s={s} />
  // What of the project's own repos is not live (GitHub issue #119): one line, and the page with all of it behind it.
  const n = s?.not_live
  const notLive = n && (n.waiting > 0 || n.open > 0) && (
    <section className="sp-sec" aria-label="Not live yet">
      <h2 className="sp-lbl">Not live yet</h2>
      <a className="sp-panel nl-link" href={navHref({ screen: 'not-live', project: s.project.key })}>
        <span className="sp-fname nl-main">
          {n.waiting ? waitsText(n.waiting, n.in_release) : 'Everything merged is live'}
          <span className="sp-sub">{[n.since !== null && `oldest ${days(n.since, now)}`,
            n.open > 0 && `${n.open} open`].filter(Boolean).join(' · ')}</span>
        </span>
        <ChevronRight className="sp-chev" aria-hidden="true" />
      </a>
    </section>
  )
  // The project's wiki context (issue #42): under the update on a wide page, last on a narrow one.
  const context = s && <ContextPanel project={s.project.key} />

  return (
    <main className="screen status-page" ref={setRoot}>
      <ProjectBar project={project} name={s?.project.name} screen="status" />
      <div className="sp-body">
        <h1 className="sp-title">{s?.project.name ?? project}</h1>
        {error && <p className="error" role="alert">{error}</p>}
        {s && <Headline s={s} />}
        {s && (wide ? (
          <div className="sp-cols wide">
            <div className="sp-col">{update}{waiting}{context}</div>
            <div className="sp-col">{needs}{notLive}{forgotten}{rest}</div>
          </div>
        ) : (
          <div className="sp-cols">{needs}{notLive}{update}{waiting}{forgotten}{rest}{context}</div>
        ))}
      </div>
    </main>
  )
}
