import { useState, type ReactNode } from 'react'
import { ChevronRight, CircleCheck, CircleHelp, FileText, Layers, type LucideIcon } from 'lucide-react'
import { actorName } from '../activity'
import { codeName, DECISION_STATUS_TEXT } from '../decisionCopy'
import { DOC_ROLE_NAME } from '../docRoles'
import { epicHref, noEpicText } from '../format'
import { type NoteConfig, obsidianHref } from '../noteLinks'
import type { Decision, DocLink, EpicDetailResponse, TaskDetailResponse } from '../types'
import Panel from './Panel'
import { shortEpicKey } from './TaskChips'
import { Sheet, SheetContent, SheetTitle } from './ui/sheet'
import AskedIn from './AskedIn'
import QuestionLink from './QuestionLink'

type Epic = EpicDetailResponse['epic'] | null
type Which = 'decisions' | 'epic' | 'notes'

const SHOWN = 3
const NOTE_ROLES = ['design', 'plan']
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
const answered = (d: Decision) => d.status !== 'open' && !!d.answer?.trim()

const movedWords = (n: number) =>
  `${n === 1 ? 'Its open question shows' : `${n} open questions show`} under ${n === 1 ? 'its task' : 'their tasks'} in Tasks`

// Open decisions first (one he may leave after the others), then the rest in the order the task gives them (newest first).
function ordered(decisions: Decision[]): Decision[] {
  return [...decisions.filter((d) => d.status === 'open' && !d.optional), ...decisions.filter((d) => d.status === 'open' && d.optional), ...decisions.filter((d) => d.status !== 'open')]
}

function counts(decisions: Decision[]) {
  const optional = decisions.filter((d) => d.status === 'open' && d.optional).length
  const open = decisions.filter((d) => d.status === 'open').length - optional
  const ans = decisions.filter(answered).length
  return { open, optional, ans, closed: decisions.length - open - optional - ans }
}

function decisionLine(d: Decision): { text: string; you: boolean } {
  if (d.status === 'open' && d.optional) return { text: 'Optional: answer it if you want to', you: false }
  if (d.status === 'open') return { text: 'Open: waiting on you', you: true }
  // Only the owner answers in Loopboard or by Telegram, so an answer with a channel and no name is his.
  if (answered(d)) {
    const by = actorName(d.answered_by) ?? (d.answered_via ? 'you' : 'answer')
    return { text: `${cap(by)}: ${d.answer!.trim()}`, you: false }
  }
  return { text: cap(DECISION_STATUS_TEXT[d.status] ?? d.status.replaceAll('_', ' ')), you: false }
}

// The task's and its epic's design and plan notes, task first.
function noteDocs(t: TaskDetailResponse): DocLink[] {
  return [...(t.docs ?? []), ...(t.epic_docs ?? [])].filter((d) => NOTE_ROLES.includes(d.role))
}

// `list`: the decisions it lists when the page shows some elsewhere (the epic page, loopboard#57: an open question
// under its task's row); `moved` of them are left out, and one line says where they are. The counts cover them all.
export function DecisionsPanel({ decisions, list: only, moved = 0, here }: { decisions: Decision[]; list?: Decision[]; moved?: number; here?: string }) {
  const [all, setAll] = useState(false)
  const list = ordered(only ?? decisions)
  const { open, optional, ans, closed } = counts(decisions)
  const aside = [open && `${open} open`, optional && `${optional} optional`, ans && `${ans} answered`, closed && `${closed} closed`].filter(Boolean).join(' · ')
  const rest = list.slice(SHOWN)
  const shown = all ? list : list.slice(0, SHOWN)
  return (
    <Panel title="Decisions" aside={aside || undefined} className="side-decisions">
      {moved > 0 && <p className="panel-body side-dec-moved">{movedWords(moved)}</p>}
      {list.length === 0 ? (moved ? null : <p className="panel-body td-none">No decisions</p>) : (
        <ul className="side-list">
          {shown.map((d) => {
            const line = decisionLine(d)
            const Icon = d.status === 'open' ? CircleHelp : CircleCheck
            return (
              <li key={d.id} className="side-dec">
                <Icon className={`side-dec-icon${line.you ? ' tone-you' : ''}`} aria-hidden="true" />
                <div className="side-dec-text">
                  <p className="side-dec-q"><b className="side-dec-code">{codeName(d.reply_code, d.answer_at)}</b>{` ${d.question}`}</p>
                  <p className={`side-dec-line${line.you ? ' tone-you' : ''}`}>{line.text}</p>
                  <AskedIn decision={d} className="side-dec-src" />
                  <QuestionLink decision={d} here={here} className="side-dec-src" />
                </div>
              </li>
            )
          })}
        </ul>
      )}
      {rest.length > 0 && (
        <button type="button" className="panel-more" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? 'Show fewer' : `${rest.length} more${rest.every(answered) ? ' answered' : ''}`}
        </button>
      )}
    </Panel>
  )
}

function EpicPanel({ epicKey, epic, none }: { epicKey: string | null; epic: Epic; none: string }) {
  const goal = epic?.goal?.trim()
  return (
    <Panel title="Epic" aside={epicKey ? shortEpicKey(epicKey) : undefined} className="side-epic">
      {epicKey ? (
        <div className="panel-body">
          <p className="side-epic-title">
            <Layers aria-hidden="true" /><a href={epicHref(epicKey, epic?.title)}>{epic?.title || epicKey}</a>
          </p>
          {goal && <p className="side-goal">{goal}</p>}
        </div>
      ) : <p className="panel-body td-none">{none}</p>}
    </Panel>
  )
}

export function NotesPanel({ docs, notes }: { docs: DocLink[]; notes: NoteConfig | null }) {
  return (
    <Panel title="Notes" aside={docs.length ? String(docs.length) : undefined} className="side-notes">
      {docs.length === 0 ? <p className="panel-body td-none">No notes</p> : (
        <ul className="side-list">
          {docs.map((d) => {
            const href = d.kind === 'url' ? d.ref : obsidianHref(d.ref, notes)
            const body = <><b className="side-note-role">{DOC_ROLE_NAME[d.role] ?? cap(d.role)}</b><span className="side-note-title">{d.title}</span></>
            return (
              <li key={`${d.role}:${d.ref}`} className="side-note">
                <FileText aria-hidden="true" />
                {href ? <a href={href} target={d.kind === 'url' ? '_blank' : undefined}
                  rel={d.kind === 'url' ? 'noopener noreferrer' : undefined}>{body}</a> : <span>{body}</span>}
              </li>
            )
          })}
        </ul>
      )}
    </Panel>
  )
}

function Row({ icon: Icon, word, value, onOpen }: { icon: LucideIcon; word: string; value: ReactNode; onOpen: () => void }) {
  return (
    <button type="button" className="side-row" onClick={onOpen}>
      <Icon className="side-row-icon" aria-hidden="true" />
      <span className="side-row-word">{word}</span>
      <span className="side-row-value">{value}</span>
      <ChevronRight className="side-row-chev" aria-hidden="true" />
    </button>
  )
}

// Decisions, Epic and Notes (design § Right sidebar): three panels beside the page when it is wide (`side`), or
// one panel of three one-tap rows on a narrow page (`rows`), each row opening its full panel in a sheet.
// An empty one says so (No decisions, No epic, No notes), so its place stays learnable.
export default function TaskSidebar({ task: t, epic, notes, layout }: {
  task: TaskDetailResponse; epic: Epic; notes: NoteConfig | null; layout: 'side' | 'rows'
}) {
  const [open, setOpen] = useState<Which | null>(null)
  const decisions = t.decisions ?? []
  const docs = noteDocs(t)
  const panels: Record<Which, ReactNode> = {
    decisions: <DecisionsPanel decisions={decisions} here={t.key} />,
    epic: <EpicPanel epicKey={t.epic_key} epic={epic} none={noEpicText(t)} />,
    notes: <NotesPanel docs={docs} notes={notes} />,
  }
  if (layout === 'side') return <>{panels.decisions}{panels.epic}{panels.notes}</>

  const { open: nOpen, optional, ans, closed } = counts(decisions)
  const firstOpen = ordered(decisions)[0]
  const decValue = decisions.length === 0 ? 'No decisions'
    : [nOpen === 1 ? `${codeName(firstOpen.reply_code, firstOpen.answer_at)} open` : nOpen ? `${nOpen} open` : '', optional ? `${optional} optional` : '', ans ? `${ans} answered` : '',
      !nOpen && !optional && !ans ? `${closed} closed` : ''].filter(Boolean).join(' · ')
  const epicValue = t.epic_key ? [shortEpicKey(t.epic_key), epic?.title].filter(Boolean).join(' ') : noEpicText(t)
  const roles = [...new Set(docs.map((d) => DOC_ROLE_NAME[d.role] ?? cap(d.role)))]
  const names: Record<Which, string> = { decisions: 'Decisions', epic: 'Epic', notes: 'Notes' }
  return (
    <Panel title="Decisions · Epic · Notes" className="side-rows">
      <Row icon={CircleHelp} word="Decisions" value={decValue} onOpen={() => setOpen('decisions')} />
      <Row icon={Layers} word="Epic" value={epicValue} onOpen={() => setOpen('epic')} />
      <Row icon={FileText} word="Notes" value={roles.length ? roles.join(' · ') : 'No notes'} onOpen={() => setOpen('notes')} />
      <Sheet open={open !== null} onOpenChange={(o) => { if (!o) setOpen(null) }}>
        <SheetContent side="bottom" className="td-sheet task-detail" aria-describedby={undefined}>
          <SheetTitle className="sr-only">{open ? names[open] : ''}</SheetTitle>
          {open && panels[open]}
        </SheetContent>
      </Sheet>
    </Panel>
  )
}
