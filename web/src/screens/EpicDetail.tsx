import { useState } from 'react'
import { Ellipsis, SquareKanban } from 'lucide-react'
import { apiPost, AuthError } from '../api'
import BackLink from '../components/BackLink'
import { ChangeTypeSelect, ChangeTypeTag, FormatGaps } from '../components/ChangeType'
import EpicBrief from '../components/EpicBrief'
import { confirmFailedWords } from '../epicPage'
import EpicTasks from '../components/EpicTasks'
import NewTaskForm from '../components/NewTaskForm'
import Panel from '../components/Panel'
import Prop from '../components/Prop'
import TaskActivity from '../components/TaskActivity'
import { shortEpicKey } from '../components/TaskChips'
import { DecisionsPanel, NotesPanel } from '../components/TaskSidebar'
import TokenPrompt from '../components/TokenPrompt'
import { Sheet, SheetContent, SheetTitle } from '../components/ui/sheet'
import { announceChange, nowSeconds, waitKind, who } from '../format'
import { projectBadgeColor } from '../labelColor'
import { navHref } from '../nav'
import { useNoteConfig } from '../noteLinks'
import { useProjects } from '../project'
import { useApi } from '../useApi'
import { useWideRoot } from '../useWideRoot'
import type { ActivityRow, DocLink, EpicDetailResponse, Relation, TaskView } from '../types'
import './taskDetail.css'

// The epic's own Home, Spec and Plan fields, shown in Notes beside its doc links.
const LINKS: ['home_url' | 'spec_url' | 'plan_url', string, string][] = [
  ['home_url', 'home', 'Home'],
  ['spec_url', 'spec', 'Spec'],
  ['plan_url', 'plan', 'Plan'],
]
// The newest rows the Activity panel shows before its "All n updates".
const ACTIVITY_ROWS = 7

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

// The epic's notes: its doc links, then its own Home, Spec and Plan fields.
function notesOf(epic: EpicDetailResponse['epic'], docs: DocLink[]): DocLink[] {
  const own = LINKS.filter(([f]) => epic[f]).map(([f, role, title]) =>
    ({ kind: 'url', ref: epic[f]!, title, role, added_by: '', added_at: 0 }) as DocLink)
  return [...docs, ...own]
}

// The epic page in design F (GitHub issue #40), the task page's look: a top bar with Back, the path, the Board button
// and `…`; the brief; the tasks grouped by status; the activity; Decisions and Notes beside them when the page is
// wide (under them when narrow). Every other property sits behind `…`.
export default function EpicDetail({ epicKey }: { epicKey: string }) {
  const k = encodeURIComponent(epicKey)
  const projects = useProjects()
  const [root, setRoot] = useState<HTMLElement | null>(null)
  const wide = useWideRoot(root)
  const [adding, setAdding] = useState(false)
  const [details, setDetails] = useState(false)
  const notes = useNoteConfig()
  const { data, needsAuth, setNeedsAuth, error, setError, load } = useApi<EpicDetailResponse>(`/api/epics/${k}`, 'Could not load the epic.')
  // Confirms the tasks an agent marked done, one by one, through the route the task page uses: the flag on the epic
  // comes from them, and the epic's own confirm-done only counts for an epic with no tasks (#40).
  // A failed confirm does not stop the others; the page reloads either way, so a task that did confirm no longer
  // shows as waiting, and then says which ones failed.
  const confirm = async (keys: string[]) => {
    const failed: string[] = []
    for (const key of keys) {
      try {
        await apiPost(`/api/tasks/${encodeURIComponent(key)}/confirm-done`)
      } catch (e) {
        if (e instanceof AuthError) { setNeedsAuth(true); return }
        failed.push(key)
      }
    }
    await load()
    if (failed.length < keys.length) announceChange()
    if (failed.length) setError(confirmFailedWords(failed))
  }
  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const epic = data?.epic
  const tasks = Array.isArray(data?.tasks) ? data.tasks : []
  const relations = epic && data ? relationLines(epic.id, tasks, data.relations ?? []) : []
  const kind = waitKind(epic?.waiting_on)
  const badge = epic ? projectBadgeColor(epic.project_key) : ''
  const now = nowSeconds()
  // Older servers send no `activity`: the events alone, as rows.
  const rows: ActivityRow[] = data?.activity ?? (data?.events ?? []).map((e) => ({ type: 'event' as const, ...e }))
  const activity = rows.filter((r) => !(r.type === 'event' && r.sync))
  const docs = epic ? notesOf(epic, Array.isArray(data?.docs) ? data.docs : []) : []
  const decisions = data?.decisions ?? []
  // Up from an epic opened by a link: its project's board.
  const parent = epic ? navHref({ screen: 'board', project: epic.project_key }) : error ? navHref({ screen: 'board' }) : null
  const side = epic && (
    <>
      {decisions.length > 0 && <DecisionsPanel decisions={decisions} />}
      <NotesPanel docs={docs} notes={notes} />
    </>
  )
  return (
    <main className="screen task-detail task-page epic-detail" ref={setRoot}>
      <header className="td-head tp-bar">
        <BackLink parent={parent} compact />
        {epic && (
          <nav className="tp-crumbs" aria-label="Breadcrumb">
            <a className="tp-proj" href={navHref({ screen: 'status', project: epic.project_key })}>
              {projects?.find((p) => p.key === epic.project_key)?.name ?? epic.project_key}
            </a>
            <span className="tp-sep" aria-hidden="true">/</span>
            <span className="td-epic">
              <span className="ekey">{shortEpicKey(epic.key)}</span>
              <span className="etitle tp-key">{epic.title}</span>
            </span>
          </nav>
        )}
        {epic && (
          <a className="tp-board" href={navHref({ screen: 'board', project: epic.project_key, epic: epic.key })}>
            <SquareKanban aria-hidden="true" />Board
          </a>
        )}
        {epic && (
          <button type="button" className="tp-more" aria-label="Details" aria-haspopup="dialog" onClick={() => setDetails(true)}>
            <Ellipsis aria-hidden="true" />
          </button>
        )}
      </header>
      {error && <p className="error tp-error" role="alert">{error}</p>}
      {epic && data && (
        <div className={`tp-cols${wide ? ' wide' : ''}`}>
          <div className="tp-main">
            <div className="ep-head">
              <h1 className="td-title">{epic.title}</h1>
              <p className="ep-sub">{`${epic.key} · ${projects?.find((p) => p.key === epic.project_key)?.name ?? epic.project_key}`}</p>
            </div>
            <EpicBrief epic={epic} tasks={tasks} last={data.last ?? null} narrow={!wide} now={now}
              onConfirm={(keys) => void confirm(keys)} />
            <EpicTasks tasks={tasks} done={epic.progress.done} total={epic.progress.total} narrow={!wide}
              onAdd={() => setAdding(true)} now={now} />
            <TaskActivity rows={activity} total={activity.length} keys={wide ? 'full' : 'short'} newestFirst
              fold={ACTIVITY_ROWS} now={now} />
            {!wide && side}
          </div>
          {wide && <aside className="tp-side" aria-label="Decisions and notes">{side}</aside>}
        </div>
      )}
      {epic && (
        <Sheet open={details} onOpenChange={setDetails}>
          <SheetContent side="right" className="td-sheet td-details-sheet task-detail epic-detail w-full sm:max-w-[480px]" aria-describedby={undefined}>
            <SheetTitle className="sr-only">Details</SheetTitle>
            <Panel title="Details" aside={<ChangeTypeTag v={epic} />} className="ep-details">
              <dl className="props panel-body">
                <Prop name="Stage"><StageTrack stage={epic.stage} column={epic.column} /></Prop>
                <Prop name="Progress">
                  <span>{`${epic.progress.done}/${epic.progress.total}`}</span>
                  {epic.progress.total > 0 && (
                    <div className="pb" aria-hidden="true" style={{ width: '100%' }}>
                      <i style={{ width: `${Math.round((100 * epic.progress.done) / epic.progress.total)}%` }} />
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
            </Panel>
          </SheetContent>
        </Sheet>
      )}
      {epic && adding && (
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
    </main>
  )
}
