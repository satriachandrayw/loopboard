import { useState } from 'react'
import { Bug, CheckSquare, ChevronDown, ChevronsUp, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { apiPost, ApiError, AuthError } from '../api'
import AnswerBox from '../components/AnswerBox'
import NeedsInput from '../components/NeedsInput'
import BackLink from '../components/BackLink'
import { ChangeTypeSelect, ChangeTypeTag, FormatChip, FormatGaps } from '../components/ChangeType'
import DecisionRow from '../components/DecisionRow'
import EvidenceBlock from '../components/EvidenceBlock'
import EvidenceForm from '../components/EvidenceForm'
import Menu from '../components/Menu'
import Prop from '../components/Prop'
import RunnerQueue from '../components/RunnerQueue'
import TaskActivity from '../components/TaskActivity'
import { EpicChip, LabelPills } from '../components/TaskChips'
import TokenPrompt from '../components/TokenPrompt'
import { DECISIONS_HEADING } from '../decisionCopy'
import { announceChange, epicHref, FLAG_TEXT, fmtWib, linksText, RED_FLAGS, STATUS_TEXT, TASK_COLUMNS, waitKind, who } from '../format'
import { projectBadgeColor } from '../labelColor'
import { QUEUE_SOURCES } from '../runnerQueueCopy'
import { navHref } from '../nav'
import { useNoteConfig } from '../noteLinks'
import { useApi } from '../useApi'
import type { ActivityRow, EpicDetailResponse, TaskDetailResponse, TaskLink } from '../types'
import './taskDetail.css'

const SOURCE: Record<string, [string, string]> = {
  kanban: ['🗂', 'Kanban card'], github: ['⑂', 'PR'], orca: ['◎', 'Orca'], 'github-issues': ['◉', 'Issue'],
  paperclip: ['📎', 'Paperclip'],
}

// The link's own state as the mockup words it: merged PRs say whether they are live yet.
function linkState(l: TaskLink): [string, string] {
  if (l.merged_at) return l.live_at ? ['live', 'done'] : ['merged, not live', 'review']
  return [l.category.replaceAll('_', ' '), l.category]
}

function LinkRows({ links }: { links: TaskLink[] }) {
  return (
    <table className="t">
      <tbody>
        {links.map((l) => {
          const [icon, word] = SOURCE[l.source] ?? ['', l.source]
          const [state, cat] = linkState(l)
          const label = `${icon ? `${icon} ` : ''}${word} "${l.title}"`
          return (
            <tr key={l.id}>
              <td>
                {l.url ? <a href={l.url} target="_blank" rel="noopener noreferrer">{label}</a> : label}
                {' '}<FormatChip missing={l.format_missing} />
              </td>
              <td className="st"><span className={`status st-${cat}`}>{state}</span></td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

const NO_GOAL = 'No goal yet — Hermes fills this when it files the work.'
const NO_CRITERIA = 'No acceptance criteria yet — Hermes fills these when it files the work.'
const NO_DECISIONS = 'No decisions linked.'
const PAGE = 10

const TYPE_ICON: Record<string, LucideIcon> = { task: CheckSquare, bug: Bug }
const PRIORITY_ICON: Record<string, LucideIcon> = { high: ChevronsUp, low: ChevronDown }
const cap = (w: string) => w.charAt(0).toUpperCase() + w.slice(1)

// The epic as a chip with its title, fetched from the epic; the key stands in until it arrives.
function DetailEpicChip({ epicKey, color }: { epicKey: string; color: string }) {
  const { data } = useApi<EpicDetailResponse>(`/api/epics/${encodeURIComponent(epicKey)}`, 'Could not load the epic.')
  return <a className="td-epic" href={epicHref(epicKey)}><EpicChip epicKey={epicKey} title={data?.epic?.title ?? epicKey} color={color} /></a>
}

// `embedded`: inside the Needs you desktop split, so a <section> rather than a second <main>.
export default function TaskDetail({ taskKey, embedded = false }: { taskKey: string; embedded?: boolean }) {
  const k = encodeURIComponent(taskKey)
  const [offset, setOffset] = useState(0)
  const { data, needsAuth, setNeedsAuth, error, setError, load } =
    useApi<TaskDetailResponse>(`/api/tasks/${k}?activity_limit=${PAGE}&activity_offset=${offset}`, 'Could not load the task.')
  const [asking, setAsking] = useState(false)
  const [confirming, setConfirming] = useState(false)  // a linked task's Confirm done asks once more
  const [busy, setBusy] = useState(false)
  const notes = useNoteConfig()

  const act = async (path: string, body: unknown, failure: string) => {
    setBusy(true)
    try {
      await apiPost(`/api/tasks/${k}/${path}`, body)
      setError(null)
      await load()
      announceChange()
    } catch (e) {
      if (e instanceof AuthError) setNeedsAuth(true)
      else setError(e instanceof ApiError && e.status === 403 ? 'Only a human can confirm a task is done.' : failure)
    } finally {
      setBusy(false)
      setAsking(false)
      setConfirming(false)
    }
  }

  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const t = data
  const linked = t ? Object.keys(t.links_summary ?? {}).length > 0 : false
  const kind = waitKind(t?.waiting_on)
  const awaiting = !!t && t.status !== 'canceled' && t.flags.includes('awaiting_confirmation')
  // A linked task hides Move (its links set the status); a human may still close it, e.g. once its agent validated it.
  const linkedOpen = !!t && linked && t.status !== 'done' && t.status !== 'canceled'
  const confirmBtn = (
    <button type="button" className="btn" disabled={busy}
      onClick={() => void act('confirm-done', undefined, 'Confirm failed.')}>Confirm done</button>
  )
  const Root = embedded ? 'section' : 'main'
  const badge = t ? projectBadgeColor(t.project_key) : ''
  const TypeIcon = (t && TYPE_ICON[t.type]) || Zap
  const PriIcon = t ? PRIORITY_ICON[t.priority] : undefined
  const goal = t?.goal?.trim() ?? ''
  const created = t?.description.startsWith('Created from') ?? false
  const labels = t?.labels ?? []
  const criteria = t?.acceptance_criteria ?? []
  const rows: ActivityRow[] = t?.activity ?? (t?.events ?? []).map((e) => ({ type: 'event' as const, ...e }))
  const total = t?.activity_total ?? rows.length
  // Up from a task opened by a link: its epic, else its project's board.
  const parent = t ? (t.epic_key ? epicHref(t.epic_key) : navHref({ screen: 'board', project: t.project_key }))
    : error ? navHref({ screen: 'board' }) : null
  return (
    <Root className="screen task-detail">
      {!embedded && <BackLink parent={parent} />}
      {error && <p className="error" role="alert">{error}</p>}
      {t && (
        <>
          <header className="td-head">
            <div className="td-top">
              <span className="key">{t.key}</span>
              <span className={`typ${t.type === 'bug' ? ' bug' : ''}`}>{t.type}</span>
              <span className={`ticon${t.type === 'bug' ? ' bug' : ''}`} aria-hidden="true"><TypeIcon /></span>
              <ChangeTypeTag v={t} />
              {PriIcon && <span className={`picon ${t.priority}`} role="img" aria-label={`${t.priority} priority`}><PriIcon aria-hidden="true" /></span>}
              <span className={`status st-${t.status}`}>{STATUS_TEXT[t.status] ?? t.status}</span>
              {t.epic_key && <DetailEpicChip epicKey={t.epic_key} color={badge} />}
              <LabelPills labels={labels} />
            </div>
            <h1 className="td-title">{t.summary}</h1>
          </header>
          <div className="td-cols">
            <div className="td-main">
              {t.ask && <AnswerBox ask={t.ask} action={awaiting && confirmBtn} controls={!embedded} />}
              <section className="td-sec">
                <h2 className="td-h">Goal</h2>
                {goal ? <p className="td-text">{goal}</p> : <p className="td-none">{NO_GOAL}</p>}
              </section>
              <section className="td-sec">
                <h2 className="td-h">Description</h2>
                <p className={`td-text${created ? ' td-muted' : ''}`}>{t.description}</p>
              </section>
              <section className="td-sec">
                <h2 className="td-h">Acceptance criteria</h2>
                {criteria.length ? (
                  <ul className="td-crit">
                    {criteria.map((c, i) => <li key={i}><span className="td-box" aria-hidden="true" />{c}</li>)}
                  </ul>
                ) : <p className="td-none">{NO_CRITERIA}</p>}
              </section>
              <p className="note reason">{t.reason}</p>
              {(t.flags.length > 0 || t.stalled) && (
                <div className="foot">
                  {t.stalled && <span className="flag flag-red">stalled</span>}
                  {t.flags.map((f) => (
                    <span key={f} className={`flag flag-${f}${RED_FLAGS.has(f) ? ' flag-red' : ''}`}>{FLAG_TEXT[f] ?? f.replaceAll('_', ' ')}</span>
                  ))}
                </div>
              )}
              {t.flags.includes('blocked_needs_input') && <NeedsInput asks={t.needs_input} here={t.key} />}
              {t.status !== 'canceled' && (
                <div className="btns">
                  {awaiting && !t.ask && confirmBtn}
                  {linkedOpen && !confirming && (
                    <button type="button" className="btn" disabled={busy} onClick={() => setConfirming(true)}>Confirm done</button>
                  )}
                  {linkedOpen && confirming && (
                    <>
                      <p className="td-confirm-note">Links stop moving this task once you confirm it.</p>
                      <button type="button" className="btn" disabled={busy}
                        onClick={() => void act('confirm-done', undefined, 'Confirm failed.')}>{`Yes, ${t.key} is done`}</button>
                      <button type="button" className="btn g" onClick={() => setConfirming(false)}>Keep it open</button>
                    </>
                  )}
                  {!linked && (
                    <Menu label="Move ▾" disabled={busy}
                      items={TASK_COLUMNS.filter(([s]) => s !== t.status).map(([s, label]) => ({
                        label, onSelect: () => void act('status', { status: s }, 'Move failed.'),
                      }))} />
                  )}
                  {asking ? (
                    <>
                      <button type="button" className="btn danger" disabled={busy}
                        onClick={() => void act('status', { status: 'canceled' }, 'Cancel failed.')}>{`Yes, cancel ${t.key}`}</button>
                      <button type="button" className="btn g" onClick={() => setAsking(false)}>Keep it</button>
                    </>
                  ) : (
                    <button type="button" className="btn g" disabled={busy} onClick={() => setAsking(true)}>Cancel task</button>
                  )}
                </div>
              )}
              {t.links.some((l) => QUEUE_SOURCES.has(l.source)) && (
                <RunnerQueue taskKey={t.key} onChanged={async () => { await load(); announceChange() }} />
              )}
              <section className="td-sec decisions">
                <h2 className="td-h">{DECISIONS_HEADING}</h2>
                {(t.decisions ?? []).length > 0
                  ? t.decisions!.map((d) => <DecisionRow key={d.id} decision={d} />)
                  : <p className="td-none">{NO_DECISIONS}</p>}
              </section>
              <TaskActivity rows={rows} total={total} offset={offset} limit={PAGE} onPage={setOffset} />
            </div>
            <aside className="td-side" aria-label="Properties">
              <h2 className="td-h">Properties</h2>
              <dl className="props">
                <Prop name="Status"><span className={`status st-${t.status}`}>{STATUS_TEXT[t.status] ?? t.status}</span></Prop>
                <Prop name="Type"><span className={`ticon${t.type === 'bug' ? ' bug' : ''}`} aria-hidden="true"><TypeIcon /></span>{` ${cap(t.type)}`}</Prop>
                <Prop name="Change type">
                  <ChangeTypeSelect path={`/api/tasks/${k}`} v={t} onAuth={() => setNeedsAuth(true)}
                    onChanged={async () => { await load(); announceChange() }} />
                </Prop>
                <Prop name="Priority">
                  {PriIcon && <span className={`picon ${t.priority}`} aria-hidden="true"><PriIcon /></span>}
                  {` ${cap(t.priority)}`}
                </Prop>
                <Prop name="Owner">{t.owner || '—'}</Prop>
                <Prop name="Waiting on">
                  {t.waiting_on ? <span className={kind ? `wait-${kind}` : undefined}>{who(t.waiting_on)}</span> : '—'}
                </Prop>
                <Prop name="Project"><span className="pbadge" style={{ background: badge }} aria-hidden="true">{t.project_key.slice(0, 1)}</span>{` ${t.project_key}`}</Prop>
                <Prop name="Epic">{t.epic_key ? <DetailEpicChip epicKey={t.epic_key} color={badge} /> : 'No epic'}</Prop>
                <Prop name="Labels">{labels.length ? <LabelPills labels={labels} /> : '—'}</Prop>
                <Prop name="Refs">{t.refs.length ? t.refs.join(', ') : '—'}</Prop>
                {t.status !== 'done' && t.status !== 'canceled' && !t.reply_code && (
                  <Prop name="Format"><FormatGaps missing={t.format_missing} v={t} /></Prop>
                )}
                {t.evidence && (
                  <Prop name="Evidence">
                    <EvidenceBlock evidence={t.evidence} docs={[...(t.docs ?? []), ...(t.epic_docs ?? [])]} cfg={notes} />
                    <EvidenceForm taskKey={t.key} owner={t.owner ?? ''} evidence={t.evidence} docs={t.docs ?? []} cfg={notes}
                      onChanged={async () => { await load(); announceChange() }} />
                  </Prop>
                )}
                <Prop name="Links">
                  {t.links.length ? <LinkRows links={t.links} /> : (linksText(t.links_summary ?? {}) || 'No links yet. Status moves by hand.')}
                </Prop>
                <Prop name="Created">{fmtWib(t.created_at)}</Prop>
                <Prop name="Updated">{fmtWib(t.updated_at)}</Prop>
              </dl>
              {t.epic_key && t.epic_next_step && (
                <p className="td-next"><b>{`Epic ${t.epic_key} · next step`}</b>{` ${t.epic_next_step}`}</p>
              )}
            </aside>
          </div>
        </>
      )}
    </Root>
  )
}
