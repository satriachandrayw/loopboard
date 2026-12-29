import { useState, type ReactNode } from 'react'
import { Bug, CheckSquare, ChevronDown, ChevronsUp, ChevronUp, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { ChangeTypeSelect, FormatChip, FormatGaps } from './ChangeType'
import EvidenceBlock from './EvidenceBlock'
import EvidenceForm from './EvidenceForm'
import NeedsInput from './NeedsInput'
import NextUpLine from './NextUpLine'
import NoEpic from './NoEpic'
import Panel from './Panel'
import Prop from './Prop'
import SourceNote from './SourceNote'
import Via from './Via'
import { LabelPills } from './TaskChips'
import { FLAG_TEXT, fmtWib, linksText, RED_FLAGS, STATUS_TEXT, waitKind, who } from '../format'
import { nothingToRelease } from '../brief'
import { linkRow } from '../sourceWords'
import type { NoteConfig } from '../noteLinks'
import type { TaskDetailResponse, TaskLink } from '../types'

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
          const [icon, word] = linkRow(l.source, l.kind)
          const [state, cat] = linkState(l)
          const label = `${icon ? `${icon} ` : ''}${word} "${l.title}"`
          return (
            <tr key={l.id}>
              <td>
                {l.url ? <a href={l.url} target="_blank" rel="noopener noreferrer">{label}</a> : label}
                {' '}<FormatChip missing={l.format_missing} />
                {l.gateway && <div className="via-row"><Via at={l} name={l.external_id} /></div>}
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

// The task's details as a panel on the page (loopboard#55, design A3; it was the `…` sheet of design F): its key facts
// (priority, links, last update), and "All details" opening the rest in place: its description, done when and one
// check at the end, every property row, the flags and Needs your input. Its actions (Move, Confirm done, Cancel
// task) are in the actions panel (TaskActions), so nothing here needs a sheet or a second place to act.
export default function TaskDetails({ task: t, badge, epicChip, notes, onChanged, onAuth }: {
  task: TaskDetailResponse
  badge: string
  epicChip: ReactNode
  notes: NoteConfig | null
  onChanged: () => Promise<void>
  onAuth: () => void
}) {
  const [all, setAll] = useState(false)
  const k = encodeURIComponent(t.key)
  const kind = waitKind(t.waiting_on)
  const TypeIcon = TYPE_ICON[t.type] || Zap
  const PriIcon = PRIORITY_ICON[t.priority]
  const labels = t.labels ?? []
  const criteria = t.acceptance_criteria ?? []
  const created = t.description.startsWith('Created from')
  const priority = (
    <>
      {PriIcon && <span className={`picon ${t.priority}`} role="img" aria-label={`${t.priority} priority`}><PriIcon aria-hidden="true" /></span>}
      {` ${cap(t.priority)}`}
    </>
  )
  const links = linksText(t.links_summary ?? {})
  const toggle = (
    <button type="button" className="panel-more td-all" aria-expanded={all} onClick={() => setAll(!all)}>
      {all ? <ChevronUp aria-hidden="true" /> : <ChevronDown aria-hidden="true" />}
      {all ? 'Fewer details' : 'All details: description, done when, type, evidence'}
    </button>
  )
  if (!all) {
    return (
      <Panel title="Details" className="td-details">
        <dl className="props panel-body td-facts">
          <Prop name="Priority">{priority}</Prop>
          <Prop name="Links">{links || 'No links yet. Status moves by hand.'}</Prop>
          <Prop name="Updated">{fmtWib(t.updated_at)}</Prop>
        </dl>
        {toggle}
      </Panel>
    )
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
            <Prop name="Priority">{priority}</Prop>
            <Prop name="Owner">{t.owner || (t.not_started ? 'Nobody yet' : '—')}</Prop>
            <Prop name="Waiting on">
              {/* An open decision for the owner (#35): the task waits on him, whatever waiter its source stored. */}
              {t.decision_ask ? <span className="wait-human">you</span>
                : t.waiting_on ? <span className={kind ? `wait-${kind}` : undefined}>{who(t.waiting_on)}</span> : t.not_started ? 'Nobody yet' : '—'}
            </Prop>
            <Prop name="Project"><span className="pbadge" style={{ background: badge }} aria-hidden="true">{t.project_key.slice(0, 1)}</span>{` ${t.project_key}`}</Prop>
            <Prop name="Epic">{t.epic_key ? epicChip
              : <NoEpic taskKey={t.key} noEpic={!!t.no_epic} onChanged={onChanged} onAuth={onAuth} />}</Prop>
            <Prop name="Labels">{labels.length ? <LabelPills labels={labels} /> : '—'}</Prop>
            <Prop name="Refs">{t.refs.length ? t.refs.join(', ') : '—'}</Prop>
            {t.status !== 'done' && t.status !== 'canceled' && !t.reply_code && (
              <Prop name="Format"><FormatGaps missing={t.format_missing} notes={t.format_notes} v={t} /></Prop>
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
        {(t.flags.length > 0 || (t.stalled && !t.not_started)) && (
          <div className="foot">
            {t.stalled && !t.not_started && <span className="flag flag-red">stalled</span>}
            {t.flags.map((f) => (
              <span key={f} className={`flag flag-${f}${RED_FLAGS.has(f) ? ' flag-red' : ''}`}>{FLAG_TEXT[f] ?? f.replaceAll('_', ' ')}</span>
            ))}
          </div>
        )}
        {t.flags.includes('blocked_needs_input') && <NeedsInput asks={t.needs_input} here={t.key} />}
      </div>
      {toggle}
    </Panel>
  )
}
