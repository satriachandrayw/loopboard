import { useState } from 'react'
import { apiPost, AuthError } from '../api'
import ActivityLog from '../components/ActivityLog'
import BackLink from '../components/BackLink'
import { ChangeTypeSelect, ChangeTypeTag, FormatGaps } from '../components/ChangeType'
import DecisionRow from '../components/DecisionRow'
import NeedsInput from '../components/NeedsInput'
import NextUpLine from '../components/NextUpLine'
import NewTaskForm from '../components/NewTaskForm'
import Prop from '../components/Prop'
import TokenPrompt from '../components/TokenPrompt'
import { DECISIONS_HEADING } from '../decisionCopy'
import { DOC_ROLE_NAME } from '../docRoles'
import { announceChange, FLAG_TEXT, linkChips, RED_FLAGS, STATUS_TEXT, taskHref, waitKind, who } from '../format'
import { projectBadgeColor } from '../labelColor'
import { navHref } from '../nav'
import { type NoteConfig, obsidianHref, useNoteConfig } from '../noteLinks'
import { useProjects } from '../project'
import { useApi } from '../useApi'
import type { DocLink, EpicDetailResponse, Relation, TaskView } from '../types'
import './taskDetail.css'
import RowSign from '../components/RowSign'
import { rowSign } from '../rowSign'

const LINKS: ['home_url' | 'spec_url' | 'plan_url', string][] = [
  ['home_url', 'Home'],
  ['spec_url', 'Spec'],
  ['plan_url', 'Plan'],
]

const NO_GOAL = 'No goal yet.'
const NO_DOCS = 'No docs linked.'

const STAGES = ['idea', 'spec', 'plan', 'build', 'review', 'ship', 'done']

// The stage track: stages before the current one filled, the current one highlighted.
function StageTrack({ stage, column }: { stage: string | null; column: string }) {
  const at = column === 'done' ? STAGES.length - 1 : STAGES.indexOf(stage ?? '')
  return (
    <div className="stage-track" aria-label={`Stage: ${column === 'done' ? 'done' : (stage ?? 'none')}`}>
      <div className="stage">
        {STAGES.map((s, i) => (
          <span key={s} className={i < at ? 'd' : i === at ? 'c' : undefined} />
        ))}
      </div>
      <div className="stagel">{column === 'done' ? 'done' : (stage ?? 'none')}</div>
    </div>
  )
}

// "X blocks Y" lines, naming this epic and its tasks; other ends show as `<type> #<id>`.
function relationLines(epicId: number, tasks: TaskView[], relations: Relation[]): string[] {
  const titles = new Map(tasks.map((t) => [t.id, t.summary]))
  const mine = (type: string, id: number) => (type === 'epic' ? id === epicId : type === 'task' && titles.has(id))
  const name = (type: string, id: number) =>
    type === 'epic' ? (id === epicId ? 'This epic' : `epic #${id}`)
      : type === 'task' ? (titles.get(id) ?? `task #${id}`) : `item #${id}`
  return relations.map((r) =>
    mine(r.from_type, r.from_id)
      ? `${name(r.from_type, r.from_id)} blocks ${name(r.to_type, r.to_id)}`
      : `${name(r.to_type, r.to_id)} is blocked by ${name(r.from_type, r.from_id)}`,
  )
}

// The epic's doc links: role, title (a URL opens in a new tab; a wiki note opens in Obsidian when a vault is set),
// and a note's path as plain text to copy.
function DocLinks({ docs, cfg }: { docs: DocLink[]; cfg: NoteConfig | null }) {
  return (
    <ul className="ev-docs td-doclinks" aria-label="Doc links">
      {docs.map((d) => {
        const note = d.kind === 'note' ? obsidianHref(d.ref, cfg) : null
        return (
          <li key={`${d.role} ${d.ref}`} className="ev-doc">
            <span className="ev-doc-text">
              <span className="ev-doc-head">
                <span className="ev-role">{DOC_ROLE_NAME[d.role] ?? d.role}</span>
                {d.kind === 'url'
                  ? <a href={d.ref} target="_blank" rel="noopener noreferrer">{d.title}</a>
                  : note
                    ? <a className="ev-doc-title" href={note} title={`Open ${d.ref} in Obsidian`}>{d.title}</a>
                    : <span className="ev-doc-title" title={d.ref}>{d.title}</span>}
              </span>
              {d.kind === 'note' && <span className="ev-doc-ref">{d.ref}</span>}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

// One task in the epic's list: key, summary with its link chips, status and owner.
// The epic's stalled flag, with how many of its tasks are stalled (#37); the flag alone when none is (its links
// or its own activity are what went quiet).
const stalledText = (n: number) => (n ? `stalled · ${n} ${n === 1 ? 'task' : 'tasks'}` : 'stalled')

function TaskRow({ task }: { task: TaskView }) {
  const chips = linkChips(task.links_summary)
  return (
    <tr>
      <td className="k"><span className="key">{task.key}</span></td>
      <td>
        <a href={taskHref(task.key)}>{task.summary}</a>
        <div className="chips-line">
          {chips.length ? chips.map((c) => <span key={c} className="chip-link">{c}</span>) : <span className="s">no links yet</span>}
          <RowSign sign={rowSign(task)} />
        </div>
      </td>
      <td className="st"><span className={`status st-${task.status}`}>{STATUS_TEXT[task.status] ?? task.status}</span></td>
      <td className="own">{task.owner || '—'}</td>
    </tr>
  )
}

export default function EpicDetail({ epicKey }: { epicKey: string }) {
  const k = encodeURIComponent(epicKey)
  const projects = useProjects()
  const [adding, setAdding] = useState(false)
  // Quiet board: tasks the worker marks `in_backlog` list only while Backlog is open.
  const [backlogOpen, setBacklogOpen] = useState(false)
  const notes = useNoteConfig()
  const { data, needsAuth, setNeedsAuth, error, setError, load } = useApi<EpicDetailResponse>(`/api/epics/${k}`, 'Could not load the epic.')
  const confirm = async () => {
    try {
      await apiPost(`/api/epics/${k}/confirm-done`)
      await load()
    } catch (e) {
      if (e instanceof AuthError) setNeedsAuth(true)
      else setError('Confirm failed.')
    }
  }
  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const epic = data?.epic
  const tasks = Array.isArray(data?.tasks) ? data.tasks : []
  const backlog = tasks.filter((t) => t.in_backlog)
  const relations = epic && data ? relationLines(epic.id, tasks, data.relations ?? []) : []
  // Which rows make the epic stalled (#37): the open tasks that are stalled themselves, counted on its flag.
  const stalledKeys = tasks.filter((t) => t.stalled && !(t as { parked?: boolean }).parked && t.status !== 'done' && t.status !== 'canceled').map((t) => t.key)
  const kind = waitKind(epic?.waiting_on)
  const stageText = epic ? (epic.column === 'done' ? 'done' : epic.stage) : null
  const badge = epic ? projectBadgeColor(epic.project_key) : ''
  const docs = epic ? LINKS.filter(([f]) => epic[f]) : []
  const docLinks = Array.isArray(data?.docs) ? data.docs : []
  const done = epic?.progress.done ?? 0
  const total = epic?.progress.total ?? 0
  // Up from an epic opened by a link: its project's board.
  const parent = epic ? navHref({ screen: 'board', project: epic.project_key }) : error ? navHref({ screen: 'board' }) : null
  return (
    <main className="screen task-detail epic-detail">
      <BackLink parent={parent} />
      {error && <p className="error" role="alert">{error}</p>}
      {epic && data && (
        <>
          <header className="td-head">
            <div className="td-top">
              <span className="key">{epic.key}</span>
              {stageText && <span className="lbl">{stageText}</span>}
              <ChangeTypeTag v={epic} />
            </div>
            <h1 className="td-title">{epic.title}</h1>
          </header>
          <div className="td-cols">
            <div className="td-main">
              <section className="td-sec">
                <h2 className="td-h">Goal</h2>
                {epic.goal ? <p className="td-text">{epic.goal}</p> : <p className="td-none">{NO_GOAL}</p>}
                <NextUpLine next={epic.next_up} label="Next step" />
              </section>
              {(epic.flags.length > 0 || epic.stalled) && (
                <div className="foot">
                  {epic.stalled && <span className="flag flag-red" title={stalledKeys.join(', ') || undefined}>{stalledText(stalledKeys.length)}</span>}
                  {epic.flags.map((f) => (
                    <span key={f} className={`flag flag-${f}${RED_FLAGS.has(f) ? ' flag-red' : ''}`}>{FLAG_TEXT[f] ?? f}</span>
                  ))}
                </div>
              )}
              {epic.flags.includes('blocked_needs_input') && <NeedsInput asks={epic.needs_input} />}
              {epic.flags.includes('awaiting_confirmation') && (
                <div className="btns">
                  <button type="button" className="btn" onClick={() => void confirm()}>Confirm done</button>
                </div>
              )}
              <section className="td-sec">
                <h2 className="td-h">{`Tasks · ${done}/${total} done`}</h2>
                <table className="t epic-tasks">
                  <tbody>
                    {tasks.filter((t) => !t.in_backlog).map((t) => <TaskRow key={t.id} task={t} />)}
                    {backlog.length > 0 && (
                      <tr className="backlog-row">
                        <td colSpan={4}>
                          <button type="button" className="add backlog-toggle" aria-expanded={backlogOpen}
                            title="Todo tasks with no question for you and no epic or no goal"
                            onClick={() => setBacklogOpen(!backlogOpen)}>
                            {`Backlog (${backlog.length})`}
                          </button>
                        </td>
                      </tr>
                    )}
                    {backlogOpen && backlog.map((t) => <TaskRow key={t.id} task={t} />)}
                    <tr>
                      <td colSpan={4}>
                        <button type="button" className="add" onClick={() => setAdding(true)}>+ Add task</button>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </section>
              {(data.decisions ?? []).length > 0 && (
                <section className="td-sec decisions">
                  <h2 className="td-h">{DECISIONS_HEADING}</h2>
                  {data.decisions!.map((d) => <DecisionRow key={d.id} decision={d} compact />)}
                </section>
              )}
              <ActivityLog events={data.events} />
              <section className="td-sec docs">
                <h2 className="td-h">Docs</h2>
                {docs.length > 0 && (
                  <ul className="td-docs">
                    {docs.map(([f, label]) => (
                      <li key={f}><a href={epic[f]!} target="_blank" rel="noreferrer">{label}</a></li>
                    ))}
                  </ul>
                )}
                {docLinks.length > 0 && <DocLinks docs={docLinks} cfg={notes} />}
                {!docs.length && !docLinks.length && <p className="td-none">{NO_DOCS}</p>}
              </section>
            </div>
            <aside className="td-side" aria-label="Properties">
              <h2 className="td-h">Properties</h2>
              <dl className="props">
                <Prop name="Stage"><StageTrack stage={epic.stage} column={epic.column} /></Prop>
                <Prop name="Progress">
                  <span>{`${done}/${total}`}</span>
                  {total > 0 && (
                    <div className="pb" aria-hidden="true" style={{ width: '100%' }}>
                      <i style={{ width: `${Math.round((100 * done) / total)}%` }} />
                    </div>
                  )}
                </Prop>
                <Prop name="Change type">
                  <ChangeTypeSelect path={`/api/epics/${k}`} v={epic} onAuth={() => setNeedsAuth(true)}
                    onChanged={async () => { await load(); announceChange() }} />
                </Prop>
                {epic.column !== 'done' && epic.column !== 'canceled' && (
                  <Prop name="Format"><FormatGaps missing={epic.format_missing} v={epic} /></Prop>
                )}
                <Prop name="Owner">{epic.owner || '—'}</Prop>
                <Prop name="Waiting on">
                  {epic.waiting_on ? <span className={kind ? `wait-${kind}` : undefined}>{who(epic.waiting_on)}</span> : '—'}
                </Prop>
                <Prop name="Project">
                  <span className="pbadge" style={{ background: badge }} aria-hidden="true">{epic.project_key.slice(0, 1)}</span>
                  {` ${epic.project_key}`}
                </Prop>
                <Prop name="Links">
                  {relations.length ? (
                    <ul className="td-rel">
                      {relations.map((line, i) => <li key={i}>{line}</li>)}
                    </ul>
                  ) : '—'}
                </Prop>
              </dl>
            </aside>
          </div>
          {adding && (
            <NewTaskForm
              projects={projects}
              initialProject={epic.project_key}
              initialEpic={epic.key}
              onCancel={() => setAdding(false)}
              onCreated={async () => {
                setAdding(false)
                await load()
                announceChange()
              }}
            />
          )}
        </>
      )}
    </main>
  )
}
