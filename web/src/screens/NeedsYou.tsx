import { useState } from 'react'
import type { MouseEvent } from 'react'
import { apiPost, ApiError, AuthError } from '../api'
import AnswerBox, { AnswerSlot, KIND_LABEL, KindLabel, Question } from '../components/AnswerBox'
import AnswerControls from '../components/AnswerControls'
import TokenPrompt from '../components/TokenPrompt'
import { ageSince, announceChange, epicHref, taskHref } from '../format'
import { navHref } from '../nav'
import { useRoute, withProject } from '../project'
import { useApi } from '../useApi'
import { useWide } from '../useNarrow'
import TaskDetail from './TaskDetail'
import type { NeedsYouRow } from '../types'

const GROUPS = ['decide', 'review', 'release', 'confirm', 'later'] as const

export const needsYouHref = (ref: string) => navHref({ screen: 'inbox', tab: 'needs', sel: ref })

function pageHref(r: NeedsYouRow): string | null {
  if (r.kind === 'task') return taskHref(r.ref)
  if (r.kind === 'epic') return epicHref(r.ref)
  return null
}

function ReleaseItems({ row }: { row: NeedsYouRow }) {
  return (
    <ul className="rel-items">
      {(row.items ?? []).map((i) => (
        <li key={i.ref} className="lnk">
          <span className="src">{i.ref.split(':')[0]}</span>
          {i.url ? <a href={i.url} target="_blank" rel="noopener noreferrer">{i.title}</a> : <span>{i.title}</span>}
        </li>
      ))}
    </ul>
  )
}

// A decision the card can answer in place: not a release row, and it has a reply code.
const showsConfirm = (r: NeedsYouRow) => r.kind === 'task' && r.reasons.includes('awaiting your confirmation')
const isDecision = (r: NeedsYouRow) =>
  r.kind !== 'release' && !!r.reply_code && r.ask_kind !== 'confirm' && !showsConfirm(r)

interface RowProps {
  row: NeedsYouRow
  wide: boolean
  selected: boolean
  busy: boolean
  onConfirm: (ref: string) => void
  onAnswered: () => void
  onMark: (code: string) => void
}

function Row({ row: r, wide, selected, busy, onConfirm, onAnswered: reload, onMark }: RowProps) {
  const onAnswered = () => { onMark(r.reply_code!); reload() }
  const [open, setOpen] = useState(false)
  const age = ageSince(r.waiting_since)
  const href = wide ? needsYouHref(r.ref) : pageHref(r)
  const select = (e: MouseEvent) => {
    if (!wide || (e.target as HTMLElement).closest('a, button, input, label, textarea, select, fieldset')) return
    window.location.hash = needsYouHref(r.ref)
  }
  const n = r.items?.length ?? 0
  return (
    <li className={`card ask${selected ? ' sel' : ''}`} onClick={select}>
      <div className="h">
        <KindLabel kind={r.ask_kind} />
        <span className="ti">{href ? <a href={href}>{r.title}</a> : r.title}</span>
        {age && <span className="pill you">{age}</span>}
      </div>
      <div className="meta">
        {r.kind === 'release' ? (
          <><span className="src">{r.project_key}</span>{` ${n} ${n === 1 ? 'change' : 'changes'} merged, not live`}</>
        ) : (
          <><span className="src">{r.kind}</span>{` ${r.ref}${r.kind === 'task' && r.epic_key ? ` · ${r.epic_key}` : ''}`}</>
        )}
      </div>
      <AnswerSlot key={r.reply_code} enabled={isDecision(r)}>
        <Question ask={r}>
          {r.context && <p className="ctx">{r.context}</p>}
          {isDecision(r) && <AnswerControls code={r.reply_code!} onAnswered={onAnswered} />}
        </Question>
      </AnswerSlot>
      {showsConfirm(r) && (
        <div className="btns">
          <button type="button" className="btn" disabled={busy} onClick={() => onConfirm(r.ref)}>Confirm done</button>
        </div>
      )}
      {r.kind === 'release' ? (
        <>
          <button type="button" className="more" aria-expanded={open} onClick={() => setOpen(!open)}>Context and details ›</button>
          {open && <ReleaseItems row={r} />}
        </>
      ) : !wide && href && <a className="more" href={href}>Context and details ›</a>}
    </li>
  )
}

function Detail({ row }: { row: NeedsYouRow }) {
  if (row.kind === 'task') return <TaskDetail key={row.ref} taskKey={row.ref} embedded />
  const age = ageSince(row.waiting_since)
  return (
    <section className="screen list task-detail">
      <header className="top">
        <div className="key">{[row.ref, row.kind, age && `waiting on you ${age}`].filter(Boolean).join(' · ')}</div>
        <h1 className="t">{row.title}</h1>
      </header>
      <div className="body">
        <AnswerBox ask={row} controls={false} />
        {row.kind === 'release' ? (
          <section className="card box">
            <h2 className="bh">Merged, not live</h2>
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

export default function NeedsYou({ selected, embedded = false }: { selected?: string | null; embedded?: boolean }) {
  const { project } = useRoute()
  const wide = useWide()
  const { data, needsAuth, setNeedsAuth, error, setError, load } =
    useApi<NeedsYouRow[]>(withProject('/api/needs-you', project), 'Could not load.')
  const [busy, setBusy] = useState(false)
  const [laterOpen, setLaterOpen] = useState(false)
  const [answered, setAnswered] = useState<Record<string, unknown>>({})
  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  // An answered decision can still be reported as waiting by its source; hide it once a reload has landed.
  const rows = (Array.isArray(data) ? data : []).filter((r) => !r.reply_code || answered[r.reply_code] === undefined || answered[r.reply_code] === data)
  const later = rows.filter((r) => r.ask_kind === 'later')
  const nowCount = rows.length - later.length
  const sel = wide ? (rows.find((r) => r.ref === selected) ?? rows.find((r) => r.ask_kind !== 'later') ?? null) : null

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
      onConfirm={(ref) => void confirm(ref)} onAnswered={() => { void load(); announceChange() }}
      onMark={(code) => setAnswered((a) => ({ ...a, [code]: data }))} />
  )
  const Wrap = embedded ? 'div' : 'main'
  const list = (
    <Wrap className="screen list needs-you">
      <div className="top">
        {!embedded && <h1 className="t">Needs you</h1>}
        <p className="s">
          {data == null
            ? 'Loading…'
            : rows.length === 0
            ? '0 items waiting on you · oldest first'
            : `${nowCount} to answer now · ${later.length} later · oldest first in each group`}
        </p>
      </div>
      <div className="body">
        {error && <p className="error" role="alert">{error}</p>}
        {data != null && rows.length === 0 && <p className="s none">Nothing needs you right now.</p>}
        {GROUPS.map((g) => {
          const group = rows.filter((r) => r.ask_kind === g)
          if (!group.length) return null
          return (
            <section key={g} className="ask-group">
              <h2 className="grp">{KIND_LABEL[g]} <span className="n">{group.length}</span></h2>
              {g === 'later' ? (
                <>
                  <button type="button" className="collapsed" aria-expanded={laterOpen} onClick={() => setLaterOpen(!laterOpen)}>
                    {`${laterOpen ? '▾' : '▸'} ${wide ? `${group.length} not due yet` : group.map((r) => `${r.ref} ${r.title}`).join(' · ')}`}
                  </button>
                  {laterOpen && <ul className="rows">{group.map(row)}</ul>}
                </>
              ) : (
                <ul className="rows">{group.map(row)}</ul>
              )}
            </section>
          )
        })}
      </div>
    </Wrap>
  )
  if (!wide) return list
  return (
    <div className="split">
      <div className="l">{list}</div>
      <div className="r">{sel && <Detail row={sel} />}</div>
    </div>
  )
}
