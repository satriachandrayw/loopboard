import { useState, type ReactNode } from 'react'
import { Bug, CheckSquare, ChevronDown, ChevronsUp, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { ChangeTypeSelect, FormatChip, FormatGaps } from './ChangeType'
import EvidenceBlock from './EvidenceBlock'
import EvidenceForm from './EvidenceForm'
import Menu from './Menu'
import NeedsInput from './NeedsInput'
import NextUpLine from './NextUpLine'
import Panel from './Panel'
import Prop from './Prop'
import SourceNote from './SourceNote'
import { LabelPills } from './TaskChips'
import { FLAG_TEXT, fmtWib, linksText, RED_FLAGS, STATUS_TEXT, TASK_COLUMNS, waitKind, who } from '../format'
import { nothingToRelease } from '../brief'
import type { NoteConfig } from '../noteLinks'
import type { TaskDetailResponse, TaskLink } from '../types'

const SOURCE: Record<string, [string, string]> = {
  kanban: ['🗂', 'Kanban card'], github: ['⑂', 'PR'], orca: ['◎', 'Orca'], 'github-issues': ['◉', 'Issue'],
  paperclip: ['📎', 'Paperclip'],
}

// The link's own state as the mockup words it: merged PRs say whether they are live yet.
function linkState(l: TaskLink): [string, string] {
  if (l.merged_at) return l.live_at ? [nothingToRelease(l) ? 'merged, nothing to release' : 'live', 'done'] : ['merged, not live', 'review']
  // a blocked link that waits on the owner is his turn, not stuck (#7)
  if (l.category === 'blocked' && l.waiting_on?.startsWith('human:')) return ['needs you', l.category]
  return [l.category.replaceAll('_', ' '), l.category]
}

// A source whose links are in more than one state (#7): the count line leads the rows, open states first.
const mixed = (summary: TaskDetailResponse['links_summary'] | undefined) =>
  Object.values(summary ?? {}).some((s) => (s.states?.length ?? 0) > 1)

// Open links first, finished ones (done, canceled, merged) after, each group in its own order.
const openFirst = (links: TaskLink[]) => {
  const shut = (l: TaskLink) => !!l.merged_at || l.category === 'done' || l.category === 'canceled'
  return [...links.filter((l) => !shut(l)), ...links.filter(shut)]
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

const NO_CRITERIA = 'Nothing in Done when yet — Hermes fills it when it files the work.'
const NO_CHECK = 'No check yet — the one check that proves the work is done.'
const TYPE_ICON: Record<string, LucideIcon> = { task: CheckSquare, bug: Bug }
const PRIORITY_ICON: Record<string, LucideIcon> = { high: ChevronsUp, low: ChevronDown }
const cap = (w: string) => w.charAt(0).toUpperCase() + w.slice(1)

// Everything of a task the page does not show up front (design F, the `…` menu): its description, done when and
// one check at the end, every property row, the flags, Needs your input, and Move, Cancel task and Confirm done with their
// confirm steps. `act` posts one write and reloads; it resolves when the write is done.
export default function TaskDetails({ task: t, badge, epicChip, notes, busy, act, onChanged, onAuth, confirmBtn }: {
  task: TaskDetailResponse
  badge: string
  epicChip: ReactNode
  notes: NoteConfig | null
  busy: boolean
  act: (path: string, body: unknown, failure: string) => Promise<void>
  onChanged: () => Promise<void>
  onAuth: () => void
  confirmBtn: ReactNode
}) {
  const [asking, setAsking] = useState(false)
  const [confirming, setConfirming] = useState(false)  // a linked task's Confirm done asks once more
  const k = encodeURIComponent(t.key)
  const linked = Object.keys(t.links_summary ?? {}).length > 0
  const awaiting = t.status !== 'canceled' && t.flags.includes('awaiting_confirmation')
  // A linked task hides Move (its links set the status); a human may still close it, e.g. once its agent validated it.
  const linkedOpen = linked && t.status !== 'done' && t.status !== 'canceled'
  const kind = waitKind(t.waiting_on)
  const TypeIcon = TYPE_ICON[t.type] || Zap
  const PriIcon = PRIORITY_ICON[t.priority]
  const labels = t.labels ?? []
  const criteria = t.acceptance_criteria ?? []
  const created = t.description.startsWith('Created from')
  const run = async (path: string, body: unknown, failure: string) => {
    await act(path, body, failure)
    setAsking(false)
    setConfirming(false)
  }
  return (
    <Panel title="Details" className="td-details">
      <div className="panel-body td-details-body">
        <section className="td-sec">
          <h3 className="td-h">Description</h3>
          <p className={`td-text${created ? ' td-muted' : ''}`}>{t.description}</p>
          {t.stopped_following_source && <SourceNote note={t.stopped_following_source} />}
        </section>
        <section className="td-sec">
          <h3 className="td-h">Done when</h3>
          {criteria.length ? (
            <ul className="td-crit">
              {criteria.map((c, i) => <li key={i}><span className="td-box" aria-hidden="true" />{c}</li>)}
            </ul>
          ) : <p className="td-none">{NO_CRITERIA}</p>}
        </section>
        <section className="td-sec">
          <h3 className="td-h">One check at the end</h3>
          {t.end_check ? <p className="td-text">{t.end_check}</p> : <p className="td-none">{NO_CHECK}</p>}
        </section>
        <aside className="td-props" aria-label="Properties">
          <dl className="props">
            <Prop name="Status">
              <span className={`status st-${t.status}`}>{STATUS_TEXT[t.status] ?? t.status}</span>
              <span className="note reason">{t.reason}</span>
            </Prop>
            <Prop name="Type"><span className={`ticon${t.type === 'bug' ? ' bug' : ''}`} aria-hidden="true"><TypeIcon /></span>{` ${cap(t.type)}`}</Prop>
            <Prop name="Change type">
              <ChangeTypeSelect path={`/api/tasks/${k}`} v={t} onAuth={onAuth} onChanged={onChanged} />
            </Prop>
            <Prop name="Priority">
              {PriIcon && <span className={`picon ${t.priority}`} role="img" aria-label={`${t.priority} priority`}><PriIcon aria-hidden="true" /></span>}
              {` ${cap(t.priority)}`}
            </Prop>
            <Prop name="Owner">{t.owner || '—'}</Prop>
            <Prop name="Waiting on">
              {/* An open decision for the owner (#35): the task waits on him, whatever waiter its source stored. */}
              {t.decision_ask ? <span className="wait-human">you</span>
                : t.waiting_on ? <span className={kind ? `wait-${kind}` : undefined}>{who(t.waiting_on)}</span> : '—'}
            </Prop>
            <Prop name="Project"><span className="pbadge" style={{ background: badge }} aria-hidden="true">{t.project_key.slice(0, 1)}</span>{` ${t.project_key}`}</Prop>
            <Prop name="Epic">{t.epic_key ? epicChip : 'No epic'}</Prop>
            <Prop name="Labels">{labels.length ? <LabelPills labels={labels} /> : '—'}</Prop>
            <Prop name="Refs">{t.refs.length ? t.refs.join(', ') : '—'}</Prop>
            {t.status !== 'done' && t.status !== 'canceled' && !t.reply_code && (
              <Prop name="Format"><FormatGaps missing={t.format_missing} v={t} /></Prop>
            )}
            {t.evidence && (
              <Prop name="Evidence">
                <EvidenceBlock evidence={t.evidence} docs={[...(t.docs ?? []), ...(t.epic_docs ?? [])]} cfg={notes} />
                <EvidenceForm taskKey={t.key} owner={t.owner ?? ''} evidence={t.evidence} docs={t.docs ?? []} cfg={notes}
                  onChanged={onChanged} />
              </Prop>
            )}
            <Prop name="Links">
              {t.links.length ? (
                <>
                  {mixed(t.links_summary) && <p className="links-count">{linksText(t.links_summary)}</p>}
                  <LinkRows links={openFirst(t.links)} />
                </>
              ) : (linksText(t.links_summary ?? {}) || 'No links yet. Status moves by hand.')}
            </Prop>
            <Prop name="Created">{fmtWib(t.created_at)}</Prop>
            <Prop name="Updated">{fmtWib(t.updated_at)}</Prop>
          </dl>
        </aside>
        {t.epic_key && <NextUpLine next={t.epic_next_up} label={`Epic ${t.epic_key} · next step`} />}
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
            {awaiting && confirmBtn}
            {linkedOpen && !confirming && !awaiting && (
              <button type="button" className="btn" disabled={busy} onClick={() => setConfirming(true)}>Confirm done</button>
            )}
            {linkedOpen && confirming && (
              <>
                <p className="td-confirm-note">Links stop moving this task once you confirm it.</p>
                <button type="button" className="btn" disabled={busy}
                  onClick={() => void run('confirm-done', undefined, 'Confirm failed.')}>{`Yes, ${t.key} is done`}</button>
                <button type="button" className="btn g" onClick={() => setConfirming(false)}>Keep it open</button>
              </>
            )}
            {!linked && (
              <Menu label="Move ▾" disabled={busy}
                items={TASK_COLUMNS.filter(([s]) => s !== t.status).map(([s, label]) => ({
                  label, onSelect: () => void run('status', { status: s }, 'Move failed.'),
                }))} />
            )}
            {asking ? (
              <>
                <button type="button" className="btn danger" disabled={busy}
                  onClick={() => void run('status', { status: 'canceled' }, 'Cancel failed.')}>{`Yes, cancel ${t.key}`}</button>
                <button type="button" className="btn g" onClick={() => setAsking(false)}>Keep it</button>
              </>
            ) : (
              <button type="button" className="btn g" disabled={busy} onClick={() => setAsking(true)}>Cancel task</button>
            )}
          </div>
        )}
      </div>
    </Panel>
  )
}
