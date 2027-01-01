import { useCallback, useEffect, useId, useRef, useState } from 'react'
import type { MouseEvent } from 'react'
import { apiGet, apiPost, ApiError, AuthError } from '../api'
import { shortTime } from '../brief'
import { cardMarker, prBarFromCounts } from '../cardFacts'
import AgentMarker from '../components/AgentMarker'
import AnswerBox, { canAskAbout, ControlsHere, KIND_LABEL, Question } from '../components/AnswerBox'
import AnswerControls from '../components/AnswerControls'
import AskedIn from '../components/AskedIn'
import QuestionAnswer, { AskAbout, QuestionMessages } from '../components/QuestionAnswer'
import QuestionLink from '../components/QuestionLink'
import MiniPrBar from '../components/MiniPrBar'
import Proof from '../components/Proof'
import TokenPrompt from '../components/TokenPrompt'
import { useAnswerKnown } from '../answerFlag'
import { CARD, placeWords, plainQuestion } from '../cardAnswer'
import { codeName, moreQuestions, OPEN_AT_SOURCE } from '../decisionCopy'
import { ageSince, announceChange, epicHref, nowSeconds, REFRESH_EVENT, taskHref } from '../format'
import { useLiveRefresh } from '../liveRefresh'
import { selectedHref, sortOf } from '../inboxLinks'
import { navHref } from '../nav'
import { why } from '../notLive'
import { useBumpOn, useNudgeOn } from '../nudgeFlag'
import { NUDGE } from '../runnerQueueCopy'
import { askedInWords } from '../openAsks'
import type { Subject } from '../questionAnswer'
import { setProject, useHash, useProjects, useRoute } from '../project'

import { useWide } from '../useNarrow'
import TaskDetail from './TaskDetail'
import { useApi } from '../useApi'
import type { EpicDetailResponse, NeedsYouPage, NeedsYouRow } from '../types'

const GROUPS = ['decide', 'review', 'release', 'confirm', 'later'] as const

// The sort is a URL word (`sort=oldest|newest`, oldest is the default and is left out of the URL); the server
// reads it as asc|desc. Oldest first is the server default, so only `newest` adds a parameter.
export type { SortName } from '../inboxLinks'

// Sets or clears one query word of the current hash route, keeping the rest of the URL. Empty clears it.
export function setListParam(name: 'project' | 'sort', value: string): void {
  const h = window.location.hash
  const i = h.indexOf('?')
  const path = i < 0 ? h : h.slice(0, i)
  const q = new URLSearchParams(i < 0 ? '' : h.slice(i + 1))
  if (value) q.set(name, value)
  else q.delete(name)
  const qs = q.toString()
  window.location.hash = qs ? `${path}?${qs}` : path
}

// A link to one row from elsewhere: the list in its default order, across every project.
// A question of a source on the gateway has a task of its own, as an ask has. What he wants beside it is the work it is about,
// as with a question card: that page also says what became of his answer.
// Any other question opens on the task it is about too, with that task's agent and actions, while that one is open (`card`; loopboard#108).
const workOf = (r: NeedsYouRow) => {
  const about = r.kind === 'task' ? r.decision?.task_key : null
  return about && (r.decision?.answer_at?.gateway || r.card?.key === about) ? about : r.ref
}
export const needsYouHref = (ref: string) => navHref({ screen: 'inbox', tab: 'needs', sel: ref })

function pageHref(r: NeedsYouRow): string | null {
  if (r.kind === 'task') return taskHref(workOf(r), workOf(r) === r.ref ? r.title : null)
  if (r.kind === 'epic') return epicHref(r.ref, r.title)
  return null
}

function ReleaseItems({ row }: { row: NeedsYouRow }) {
  return (
    <>
      <ul className="rel-items">
        {(row.items ?? []).map((i) => (
          <li key={i.ref} className="lnk">
            <span className="src">{i.ref.split(':')[0]}</span>
            {i.url ? <a href={i.url} target="_blank" rel="noopener noreferrer">{i.title}</a> : <span>{i.title}</span>}
            {why(i.why) && <span className="s">{`${why(i.why)}, not counted`}</span>}
          </li>
        ))}
      </ul>
      {row.project_key && <a className="more" href={navHref({ screen: 'not-live', project: row.project_key })}>{`See ${row.title.split(': ')[0]}: not live yet ›`}</a>}
    </>
  )
}

// Why the folded rows of Later are not to answer now. With optional ones the phone says it in counts too: their titles would fill it.
function laterLine(group: NeedsYouRow[], wide: boolean): string {
  const optional = group.filter((r) => r.optional).length
  if (optional) {
    const after = group.filter((r) => !r.optional && r.waits_for).length
    const date = group.length - optional - after
    return [after && `${after} waiting for other work`, date && `${date} not due yet`, `${optional} optional`].filter(Boolean).join(' · ')
  }
  if (wide) return `${group.length} ${group.some((r) => r.waits_for) ? 'waiting for a date or for other work' : 'not due yet'}`
  return group.map((r) => `${r.ref} ${r.title}${r.waits_for ? `, after ${r.waits_for.map((w) => w.key).join(', ')}` : ''}`).join(' · ')
}

interface RowProps {
  row: NeedsYouRow
  wide: boolean
  selected: boolean
  busy: boolean
  onConfirm: (ref: string) => void
  onAnswered: (row: NeedsYouRow, said?: string) => void
}

// The task or epic a row's question is on. One with a D-code is written about on the task the row names.
const subjectOf = (r: NeedsYouRow): Subject => ({ kind: r.kind === 'epic' ? 'epic' : 'task', key: r.decision ? workOf(r) : r.ref })

// A Confirm done row. A question of its own on such a task is answered like any other.
const confirms = (r: NeedsYouRow) => r.kind === 'task' && !r.in_words && !r.decision && r.reasons.includes('awaiting your confirmation')

// A decision card: a task or epic ask with a reply code, not a release and not a Confirm done row.
const isDecision = (r: NeedsYouRow) =>
  r.kind !== 'release' && !!r.reply_code && !confirms(r)

// The strip on top of a row (design F): the PR bar and title of the task it is about, how much of it is live, and its
// agent's marker. An epic has neither; the Release row's bar is its merged work.
function Strip({ row: r, href, n }: { row: NeedsYouRow; href: string | null; n: number }) {
  const now = nowSeconds()
  const release = r.kind === 'release'
  const bar = release ? { segments: Array<'merged'>(n).fill('merged'), label: `0 of ${n} live` } : prBarFromCounts(r.card?.pr_counts)
  // The Release row's title is `<project>: <n> merged, ...`; the count is its question line below.
  const title = release ? `${r.title.split(': ')[0]} release` : r.card?.title ?? r.title
  const sub = bar?.label ?? (r.kind === 'epic' ? 'epic' : null)
  return (
    <div className="nr-strip">
      {bar && <MiniPrBar segments={bar.segments} />}
      <span className="ti" title={title}>{href ? <a href={href}>{title}</a> : title}</span>
      {sub && <span className="nr-live">{`· ${sub}`}</span>}
      {r.card && <AgentMarker marker={cardMarker(r.card, now)} now={now} />}
    </div>
  )
}

function Row({ row: r, wide, selected, busy, onConfirm, onAnswered }: RowProps) {
  const answerOn = useAnswerKnown()
  // Whether the answer part is open: his own choice. The selected row's question is answered in the panel beside it (loopboard#130), so
  // it opens by itself only for what that panel does not hold: the release, or with answering switched off.
  const [chosen, setChosen] = useState<boolean | null>(null)
  const open = chosen ?? (selected && (r.kind === 'release' || answerOn === false))
  // Once opened it stays mounted (hidden), so what he typed is still there when he opens it again.
  const [opened, setOpened] = useState(open)
  if (open && !opened) setOpened(true)
  const [live, setLive] = useState(false)
  const panelId = useId()
  // A Confirm done row (issue #36): with the nudge and the bump box on, it leads to the task page, whose box takes
  // what is missing (on a wide screen the split's task page). Switched off, the row is the one before.
  const confirmRow = confirms(r)
  const nudgeOn = useNudgeOn(confirmRow)
  const bumpOn = useBumpOn(confirmRow)
  const tell = nudgeOn && bumpOn
  // One that names no agent: no link to a box that cannot send, and a line that promises no note.
  const noAgent = tell && confirmRow && !r.waiting_on?.startsWith('agent:')
  // Only the standard confirm line changes: a question of his own (a stored decide) keeps its reply line.
  const ask = noAgent && r.ask_kind === 'confirm' ? { ...r, answer_how: NUDGE.confirmNoAgent } : r
  const hash = useHash()
  const href = wide ? selectedHref(r.ref, hash) : pageHref(r)
  // The strip's title opens the task it names; on a wide screen it selects the row, like the rest of it.
  const titleHref = !wide && r.card ? taskHref(r.card.key) : href
  const show = () => { window.location.hash = selectedHref(r.ref, window.location.hash) }
  // Clicks on the answer controls (and any other control) never change the selection.
  const select = (e: MouseEvent) => {
    if (!wide || (e.target as HTMLElement).closest('a, button, input, label, textarea, select, fieldset')) return
    show()
  }
  const toggle = () => {
    setChosen(!open)
    if (!open && wide) show()
  }
  const release = r.kind === 'release'
  const n = r.items?.filter((i) => !i.why).length ?? 0
  // The task the decision belongs to, when its row is the ask's own task (loopboard#58): several asks of one task
  // each list as a row, and this names the task they share.
  const forTask = r.kind === 'task' && r.decision?.task_key && r.decision.task_key !== workOf(r) ? r.decision.task_key : null
  const at = r.decision?.asked_at ?? r.waiting_since
  const when = at == null ? null : shortTime(at)
  // Code, who asked and when; the Release row, how long its oldest work has waited.
  const by = release ? ['Release', when && `oldest merged ${when}`]
    : [isDecision(r) && r.decision ? codeName(r.reply_code, r.decision.answer_at) : KIND_LABEL[r.ask_kind], r.decision?.asked_in?.name, when, r.more_questions ? moreQuestions(r.more_questions) : null]
  if (r.optional) by.unshift('Optional')
  // A source on the gateway: its one-answer question reads like any question answered here.
  const plain = plainQuestion(r.decision)
  const source = r.decision?.answer_at?.gateway ? r.decision.answer_at.source : undefined
  const back = r.decision?.card_form?.not_sent ?? r.decision?.not_sent
  const confirmBtn = <button type="button" className="nr-btn" disabled={busy} onClick={() => onConfirm(r.ref)}>Confirm done</button>
  const rest = { ...ask, question: null, missing_question: false }
  return (
    <li className={`card ask${selected ? ' sel' : ''}${r.optional ? ' optional' : ''}`} onClick={select}>
      <Strip row={r} href={titleHref} n={n} />
      <div className="nr-body">
        <div className="nr-main">
          <p className={`nr-by${r.ask_kind === 'later' ? ' quiet' : ''}`}>{by.filter(Boolean).join(' · ')}</p>
          <Question ask={{ ...ask, question: release ? `${n} merged, waiting for the release` : ask.question }} how={confirmRow} />
          {r.waits_for && (
            <p className="nr-after">{'Waits for '}{r.waits_for.map((w, i) => (
              <span key={w.key}>{i > 0 && ', '}<a href={taskHref(w.key)}>{w.key}</a>{` ${w.summary}`}</span>
            ))}</p>
          )}
          {back && !open && <p className="nr-back">{source ? CARD.rowBackAt(placeWords(source).short(back.reason)) : CARD.rowBack(back.reason)}</p>}
        </div>
        {confirmRow
          ? !r.proof && confirmBtn
          : (
            <button type="button" className={`nr-btn${r.ask_kind === 'later' ? ' quiet' : ''}`} aria-expanded={open} aria-controls={panelId} onClick={toggle}>
              {open ? 'Close' : release ? 'Review' : 'Answer'}
            </button>
          )}
      </div>
      {/* The button comes after what he judges by, so the text has the whole width. */}
      {confirmRow && r.proof && <div className="nr-proof"><Proof proof={r.proof} />{confirmBtn}</div>}
      {confirmRow && tell && !noAgent && href && <a className="more confirm-tell" href={href}>{NUDGE.confirmRow} ›</a>}
      {!confirmRow && (
        <div id={panelId} className="nr-panel" hidden={!open}>
          {opened && (
            <>
              {release && r.question && <p className="nr-ask">{r.question}</p>}
              {r.optional && <p className="s">Optional: no work waits for this answer.</p>}
              {!release && (
                <p className="meta">
                  <span className="src">{r.kind}</span>{` ${workOf(r)}${r.kind === 'task' && r.epic_key ? ` · ${r.epic_key}` : ''}`}
                  {forTask && <>{' · for '}<a className="for-task" href={taskHref(forTask)}>{forTask}</a></>}
                </p>
              )}
              <ControlsHere.Provider value={live}>
                <Question ask={rest}>
                  {/* A card answered in the row is read in the row: all the agent wrote, not the task's own line. */}
                  {r.decision?.card_form && !plain ? r.decision.context && <p className="ctx whole">{r.decision.context}</p>
                    : r.context && !release && <p className="ctx">{r.context}</p>}
                  {r.decision && <AskedIn decision={r.decision} className="s src-line" />}
                  {/* Only what he may want to change: a question on its own record, or linked by hand, already sits under its task. */}
                  {r.decision && (r.decision.link?.undo || !r.decision.task_key) && <QuestionLink decision={r.decision} className="s src-line" />}
                  {askedInWords(r) ? (
                    <QuestionAnswer key={r.question} subject={subjectOf(r)} onLive={setLive} onAnswered={(said) => onAnswered(r, said)} />
                  ) : isDecision(r) && (
                    <AnswerControls key={r.reply_code!} code={r.reply_code!} decision={r.decision ?? null}
                      onAnswered={() => onAnswered(r)} onLive={setLive} />
                  )}
                  {live && canAskAbout(r.decision) && <AskAbout subject={subjectOf(r)} code={r.decision.reply_code} />}
                </Question>
              </ControlsHere.Provider>
              {release && <ReleaseItems row={r} />}
              {/* The controls link a source-owned question themselves; with answering off there are none. */}
              {r.url && !release && !(answerOn && r.decision?.answer_at && !plain) && (
                <a className="src-link" href={r.url} target="_blank" rel="noopener noreferrer">{OPEN_AT_SOURCE}</a>
              )}
              {!wide && href && <a className="more" href={href}>Context and details ›</a>}
            </>
          )}
        </div>
      )}
    </li>
  )
}

// What he wrote about an epic's question, once it is answered.
function EpicSaid({ epic }: { epic: string }) {
  const { data, load } = useApi<EpicDetailResponse>(`/api/epics/${encodeURIComponent(epic)}`, '')
  useEffect(() => {
    const again = () => void load()
    window.addEventListener(REFRESH_EVENT, again)
    return () => window.removeEventListener(REFRESH_EVENT, again)
  }, [load])
  return <QuestionMessages messages={data?.question_messages} open={[data?.ask?.question ?? null]} />
}

function Detail({ row, answered, onAnswered }: { row: NeedsYouRow; answered: boolean; onAnswered: (said?: string) => void }) {
  if (row.kind === 'task') return <TaskDetail key={row.ref} taskKey={workOf(row)} embedded onAnswered={onAnswered} />
  const age = ageSince(row.waiting_since)
  return (
    <section className="screen list task-detail">
      <header className="top">
        <div className="key">{[row.ref, row.kind, age && `waiting on you ${age}`].filter(Boolean).join(' · ')}</div>
        <h1 className="t">{row.title}</h1>
      </header>
      <div className="body">
        {answered ? <EpicSaid epic={row.ref} />
          : <AnswerBox key={row.ref} ask={row} controls={row.kind === 'epic'} subject={row.kind === 'epic' ? subjectOf(row) : undefined} onAnswered={onAnswered} />}
        {row.kind === 'release' ? (
          <section className="card box">
            <h2 className="bh">Merged, waiting for the release</h2>
            <ReleaseItems row={row} />
          </section>
        ) : (
          <section className="card box">
            <h2 className="bh">Context</h2>
            {row.context && <p className="goal">{row.context}</p>}
            <p className="dw"><a href={epicHref(row.ref)}>Open the epic ›</a></p>
          </section>
        )}
      </div>
    </section>
  )
}

// Rows per page. The server returns each row's decision view with it, so a page costs one list read.
export const NEEDS_PAGE = 20

interface Loaded { rows: NeedsYouRow[]; total: number; toAnswer: number }
// A missing or non-page body reads as an empty list, so the screen never crashes on a stray response.
const loaded = (p: NeedsYouPage | NeedsYouRow[] | null): Loaded => {
  if (Array.isArray(p)) return { rows: p, total: p.length, toAnswer: p.filter((r) => r.ask_kind !== 'later').length }
  return { rows: p?.rows ?? [], total: p?.total ?? 0, toAnswer: p?.to_answer ?? 0 }
}

export default function NeedsYou({ selected, embedded = false }: { selected?: string | null; embedded?: boolean }) {
  const { project } = useRoute()
  const sortName = sortOf(useHash())
  const projects = useProjects()
  const wide = useWide()
  const [data, setData] = useState<Loaded | null>(null)
  const [needsAuth, setNeedsAuth] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [more, setMore] = useState(false)
  const [laterOpen, setLaterOpen] = useState(false)
  // The row he just answered: the panel stays on it, with his answer, until he picks another one.
  const [done, setDone] = useState<NeedsYouRow | null>(null)
  useEffect(() => setDone((d) => (d && selected && d.ref !== selected ? null : d)), [selected])
  const shown = useRef(0)
  shown.current = data?.rows?.length ?? 0

  const pageUrl = (limit: number, offset: number) => {
    const q = new URLSearchParams()
    if (project) q.set('project', project)
    if (sortName === 'newest') q.set('sort', 'desc')
    q.set('limit', String(limit))
    if (offset) q.set('offset', String(offset))
    return `/api/needs-you?${q}`
  }
  const failed = (e: unknown) => {
    if (e instanceof AuthError) setNeedsAuth(true)
    else setError('Could not load.')
  }
  // First page, or a quiet reload that keeps every row already shown (capped at the server's page max of 100).
  // It never clears the list, so the scroll, the open 'Show more' pages and the forms stay as they are.
  const load = useCallback(async () => {
    try {
      const limit = Math.min(100, Math.max(NEEDS_PAGE, shown.current))
      const p = await apiGet<NeedsYouPage>(pageUrl(limit, 0))
      setData(loaded(p))
      setNeedsAuth(false)
      setError(null)
    } catch (e) {
      failed(e)
    }
    // pageUrl changes with the project and the sort only
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project, sortName])
  useEffect(() => {
    void load()
  }, [load])
  // Any write elsewhere (the task page, the board, another row) announces a change: refresh quietly.
  useEffect(() => {
    const onChange = () => void load()
    window.addEventListener(REFRESH_EVENT, onChange)
    return () => window.removeEventListener(REFRESH_EVENT, onChange)
  }, [load])
  // Back on the tab: the same quiet reload (#35).
  useLiveRefresh(load)
  // An answered row leaves at once (the server hides answered decisions); the reload then confirms it.
  const answered = (r: NeedsYouRow, said?: string) => {
    setData((d) => d && {
      ...d,
      rows: d.rows.filter((x) => !(x.kind === r.kind && x.ref === r.ref)),
      total: Math.max(0, d.total - 1),
      toAnswer: r.ask_kind === 'later' ? d.toAnswer : Math.max(0, d.toAnswer - 1),
    })
    setDone(r)
    setNotice(said ? `${said} ${workOf(r)} shows the reply.` : r.decision?.card_form ? `Answer queued for ${workOf(r)}. Its task shows when it is sent.` : `Answer saved for ${workOf(r)}.`)
    // The answer's own event (AnswerControls) triggers the quiet reload; no second fetch here.
  }
  const pickProject = (key: string) => {
    setProject(key)
    setListParam('project', key)
  }
  // Project choices: All, then every project in the app (the list shows only the ones with rows).
  const projectKeys = projects ?? []
  const showMore = async () => {
    setMore(true)
    try {
      const p = await apiGet<NeedsYouPage>(pageUrl(NEEDS_PAGE, shown.current))
      setData((d) => (d ? { ...loaded(p), rows: [...d.rows, ...p.rows] } : d))
    } catch (e) {
      failed(e)
    } finally {
      setMore(false)
    }
  }

  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const rows = data?.rows ?? []
  const total = data?.total ?? 0
  const sel = wide ? (rows.find((r) => r.ref === selected) ?? done ?? rows.find((r) => r.ask_kind !== 'later') ?? null) : null

  const confirm = async (ref: string) => {
    setBusy(true)
    try {
      await apiPost(`/api/tasks/${encodeURIComponent(ref)}/confirm-done`)
      await load()
      announceChange()
    } catch (e) {
      if (e instanceof AuthError) setNeedsAuth(true)
      else setError(e instanceof ApiError && e.status === 403 ? 'Only a human can confirm a task is done.' : 'Confirm failed.')
    } finally {
      setBusy(false)
    }
  }

  const row = (r: NeedsYouRow) => (
    <Row key={`${r.kind}:${r.ref}`} row={r} wide={wide} selected={sel?.ref === r.ref} busy={busy}
      onConfirm={(ref) => void confirm(ref)} onAnswered={answered} />
  )
  const Wrap = embedded ? 'div' : 'main'
  const list = (
    <Wrap className="screen list needs-you">
      <div className="top">
        {!embedded && <h1 className="t">Needs you</h1>}
        <p className="s">
          {data == null
            ? 'Loading…'
            : total === 0
            ? `0 items waiting on you · ${sortName === 'newest' ? 'newest' : 'oldest'} first`
            : `${data.toAnswer} to answer now · ${total - data.toAnswer} later · ${sortName === 'newest' ? 'newest' : 'oldest'} first in each group`}
        </p>
        <div className="list-tools">
          <label>
            <span>Project</span>
            <select aria-label="Project" value={project} onChange={(e) => pickProject(e.target.value)}>
              <option value="">All projects</option>
              {projectKeys.map((p) => <option key={p.key} value={p.key}>{p.key}</option>)}
            </select>
          </label>
          <label>
            <span>Sort</span>
            <select aria-label="Sort" value={sortName} onChange={(e) => setListParam('sort', e.target.value === 'newest' ? 'newest' : '')}>
              <option value="oldest">Oldest first</option>
              <option value="newest">Newest first</option>
            </select>
          </label>
        </div>
        {notice && <p className="s" role="status">{notice}</p>}
      </div>
      <div className="body">
        {error && <p className="error" role="alert">{error}</p>}
        {data != null && total === 0 && <p className="s none">Nothing needs you right now.</p>}
        {GROUPS.map((g) => {
          const group = rows.filter((r) => r.ask_kind === g)
          if (!group.length) return null
          return (
            <section key={g} className="ask-group">
              <h2 className="grp">{KIND_LABEL[g]} <span className="n">{group.length}</span></h2>
              {g === 'later' ? (
                <>
                  <button type="button" className="collapsed" aria-expanded={laterOpen} onClick={() => setLaterOpen(!laterOpen)}>
                    {`${laterOpen ? '▾' : '▸'} ${laterLine(group, wide)}`}
                  </button>
                  {laterOpen && <ul className="rows">{group.map(row)}</ul>}
                </>
              ) : (
                <ul className="rows">{group.map(row)}</ul>
              )}
            </section>
          )
        })}
        {data != null && total > rows.length && (
          <button type="button" className="more" disabled={more} onClick={() => void showMore()}>
            {`Show ${Math.min(NEEDS_PAGE, total - rows.length)} more`}
          </button>
        )}
      </div>
    </Wrap>
  )
  if (!wide) return list
  return (
    <div className="split">
      <div className="l">{list}</div>
      <div className="r">{sel && <Detail row={sel} answered={sel === done} onAnswered={(said) => answered(sel, said)} />}</div>
    </div>
  )
}
