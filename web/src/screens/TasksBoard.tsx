import { useCallback, useEffect, useRef, useState } from 'react'
import type { DragEvent } from 'react'
import { apiGet, apiPost, AuthError } from '../api'
import NewTaskForm from '../components/NewTaskForm'
import Breadcrumb from '../components/Breadcrumb'
import { usePhoneView } from '../boardList'
import { TasksList, ViewSwitch } from '../components/BoardList'
import { QuietBar } from '../components/QuietSources'
import TaskCard, { MarkerLegend } from '../components/TaskCard'
import { shortEpicKey } from '../components/TaskChips'
import TokenPrompt from '../components/TokenPrompt'
import { FileText } from 'lucide-react'
import { announceChange, epicHref, MOVE_COLUMNS, nowSeconds, onYou, OPEN_TASK, TASK_COLUMNS, taskHref, waitKind } from '../format'
import { useLiveRefresh } from '../liveRefresh'
import { sentToAgent } from '../pendingSend'
import { navHref } from '../nav'
import { useNamePage } from '../pageName'
import { useProjects, useRoute } from '../project'
import { useNarrow } from '../useNarrow'
import type { TaskLane, TasksBoardResponse, TaskView } from '../types'

const laneId = (lane: TaskLane) => lane.epic?.key ?? 'none'
const foldKey = (project: string) => `loopboard.lanes.${project}`

function readFolded(project: string): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(foldKey(project)) ?? '[]')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : []
  } catch {
    return []
  }
}

function LaneHead({ lane, folded, onToggle }: { lane: TaskLane; folded: boolean; onToggle: () => void }) {
  const p = lane.epic?.progress
  return (
    <div className="laneh">
      <button type="button" className="fold" aria-expanded={!folded} onClick={onToggle}>
        <span aria-hidden="true">{folded ? '▸' : '▾'}</span>
        {lane.epic ? (
          <>
            <span className="key">{lane.epic.key}</span>
            <span className="ttl">{lane.epic.title}</span>
          </>
        ) : (
          <span className="ttl">No epic</span>
        )}
      </button>
      {p ? (
        <>
          <span className="pbx" aria-hidden="true">
            <i style={{ width: p.total ? `${Math.round((100 * p.done) / p.total)}%` : '0%' }} />
          </span>
          <span className="m">{`${p.done}/${p.total}${folded ? ' · collapsed' : ''}`}</span>
        </>
      ) : (
        <span className="m">{folded ? 'small or one-off work · collapsed' : 'small or one-off work'}</span>
      )}
    </div>
  )
}

export default function TasksBoard() {
  const route = useRoute()
  const epic = route.epic
  // A bare epic key (DEMO-E1) names its project.
  const project = route.project || epic.replace(/-E\d+$/, '')
  const projects = useProjects()
  const narrow = useNarrow()
  const [waiting, setWaiting] = useState('')
  const [data, setData] = useState<TasksBoardResponse | null>(null)
  const [needsAuth, setNeedsAuth] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [folded, setFolded] = useState<string[]>(() => (project ? readFolded(project) : []))
  const [tab, setTab] = useState(0)
  const [adding, setAdding] = useState(false)
  const [view, setView] = usePhoneView()
  // Quiet board: tasks the worker marks `in_backlog` show only while Backlog is open.
  const [backlogOpen, setBacklogOpen] = useState(false)
  const seq = useRef(0)

  useEffect(() => setFolded(project ? readFolded(project) : []), [project])

  const load = useCallback(async () => {
    if (!project) return
    const n = ++seq.current
    try {
      const d = await apiGet<TasksBoardResponse>(`/api/projects/${encodeURIComponent(project)}/tasks`)
      if (n !== seq.current) return
      setData(d)
      setNeedsAuth(false)
      setError(null)
    } catch (e) {
      if (n !== seq.current) return
      if (e instanceof AuthError) setNeedsAuth(true)
      else setError('Could not load the tasks.')
    }
  }, [project])

  useEffect(() => {
    setData(null)
    void load()
  }, [load])
  // Back on the tab: a quiet re-read (#35), without clearing the cards first.
  useLiveRefresh(load)

  const toggle = (id: string) => {
    const next = folded.includes(id) ? folded.filter((x) => x !== id) : [...folded, id]
    setFolded(next)
    localStorage.setItem(foldKey(project), JSON.stringify(next))
  }

  const move = async (key: string, status: string) => {
    try {
      await apiPost(`/api/tasks/${encodeURIComponent(key)}/status`, { status })
      await load()
      announceChange()
    } catch (e) {
      if (e instanceof AuthError) setNeedsAuth(true)
      else setError('Move failed.')
    }
  }

  const dropOn = (target: string) => (e: DragEvent<HTMLElement>) => {
    e.preventDefault()
    const key = e.dataTransfer.getData('text/plain')
    const from = e.dataTransfer.getData('application/x-loopboard-task')
    if (key && from && from !== target) void move(key, target)
  }

  const allLanes = data && Array.isArray(data.lanes) ? data.lanes : []
  const epicTitle = allLanes.find((l) => l.epic?.key === epic)?.epic?.title ?? null
  useNamePage('board', epic, epic, needsAuth ? null : epicTitle)

  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />

  const now = nowSeconds()
  // "you" means a question of its own on Needs you (onYou), not the stored waiter.
  const keep = (t: TaskView) => !waiting || (waiting === 'human' ? onYou(t) && !sentToAgent(t) : waitKind(t.waiting_on) === waiting)
  const matching = (lane: TaskLane, col: string) => (lane.tasks[col] ?? []).filter(keep)
  // An opened Backlog follows the default cards, so what was already there stays on top.
  const cell = (lane: TaskLane, col: string) => {
    const ts = matching(lane, col)
    const shown = ts.filter((t) => !t.in_backlog)
    return backlogOpen ? [...shown, ...ts.filter((t) => t.in_backlog)] : shown
  }
  const lanes = epic ? allLanes.filter((l) => l.epic?.key === epic) : allLanes
  const epicLane = epic ? lanes[0] : undefined
  const projectName = projects?.find((p) => p.key === project)?.name ?? project
  const waitingOnYou = epicLane
    ? OPEN_TASK.flatMap((c) => cell(epicLane, c)).filter((t) => onYou(t) && !sentToAgent(t)).length
    : 0
  const backlog = lanes.reduce((n, l) => n + TASK_COLUMNS.reduce((m, [c]) => m + matching(l, c).filter((t) => t.in_backlog).length, 0), 0)
  const card = (t: TaskView) => (
    <TaskCard key={t.key} task={t} nowSeconds={now} draggable={Object.keys(t.links_summary).length === 0} />
  )

  return (
    <main className="screen board tasks-board">
      {epic ? (
        // The epic's board (navigation D2): the path up to its project's status and its epic's page, and the one
        // Epic page button back (issue #40).
        <header className="tp-bar eb-path">
          <nav className="tp-crumbs" aria-label="Breadcrumb">
            <a className="tp-proj" href={navHref({ screen: 'status', project })}>{projectName}</a>
            <span className="tp-sep" aria-hidden="true">/</span>
            <a className="td-epic" href={epicHref(epic, epicTitle)}>
              <span className="ekey">{shortEpicKey(epic)}</span>
              {epicTitle && <span className="etitle">{epicTitle}</span>}
            </a>
            <span className="tp-sep" aria-hidden="true">/</span>
            <span className="tp-key">Board</span>
          </nav>
          <a className="tp-board epic-page-link" href={epicHref(epic, epicTitle)}><FileText aria-hidden="true" />Epic page</a>
        </header>
      ) : <Breadcrumb screen="board" project={project} projects={projects} />}
      {narrow && (
        <div className="top board-top">
          <h1 className="t">{project ? `${project} tasks` : 'Tasks'}</h1>
          <ViewSwitch view={view} onChange={setView} />
        </div>
      )}
      <div className="filters">
        <label className="chip select">
          <span>Waiting on:</span>
          <select aria-label="Waiting on" value={waiting} onChange={(e) => setWaiting(e.target.value)}>
            <option value="">anyone</option>
            <option value="human">you</option>
            <option value="agent">an agent</option>
            <option value="source">a source</option>
          </select>
        </label>
        {backlog > 0 && (
          <button type="button" className="chip backlog-toggle" aria-expanded={backlogOpen}
            title="Todo tasks with no question for you and no epic or no goal"
            onClick={() => setBacklogOpen(!backlogOpen)}>
            {`Backlog (${backlog})`}
          </button>
        )}
        {project && <button type="button" className="btn add-task" onClick={() => setAdding(true)}>+ Task</button>}
      </div>
      {epic && epicLane?.epic && (
        <div className="epic-strip">
          {epicLane?.epic && (
            <>
              <span>{`${epicLane.epic.progress.done} of ${epicLane.epic.progress.total} tasks done`}</span>
              {waitingOnYou > 0 && <span className="text-you">{`${waitingOnYou} waiting on you`}</span>}
              <span className="pbx" aria-hidden="true">
                <i style={{ width: epicLane.epic.progress.total ? `${Math.round((100 * epicLane.epic.progress.done) / epicLane.epic.progress.total)}%` : '0%' }} />
              </span>
            </>
          )}
        </div>
      )}
      <QuietBar />
      {error && <p className="error" role="alert">{error}</p>}
      {epic && data != null && !epicLane && <p className="s none">No tasks in this epic yet.</p>}
      {!project ? (
        <section className="empty panel">
          <h1 className="t">Pick a project to see its tasks</h1>
          <p className="s">A Tasks board always shows one project, one lane per epic.</p>
        </section>
      ) : narrow && view === 'list' ? (
        // Phone (#52): one list grouped by column; Board keeps the column tabs below.
        <TasksList columns={TASK_COLUMNS} lanes={lanes} cell={cell} nowSeconds={now} />
      ) : narrow ? (
        <>
          <div role="tablist" className="stabs">
            {TASK_COLUMNS.map(([c, label], i) => (
              <button key={c} type="button" role="tab" aria-selected={i === tab}
                className={i === tab ? 'on' : undefined} onClick={() => setTab(i)}>
                {`${label} ${lanes.reduce((n, l) => n + cell(l, c).length, 0)}`}
              </button>
            ))}
          </div>
          <div className="pcol">
            {lanes.map((lane) => {
              const tasks = cell(lane, TASK_COLUMNS[tab][0])
              if (!tasks.length) return null
              return (
                <section key={laneId(lane)}>
                  <h3 className="plane">{lane.epic ? `${lane.epic.key} · ${lane.epic.title}` : 'No epic'}</h3>
                  {tasks.map(card)}
                </section>
              )
            })}
          </div>
          <MarkerLegend />
        </>
      ) : (
        <>
          <div className="colhead">
            {TASK_COLUMNS.map(([c, label]) => <div key={c}>{label}</div>)}
          </div>
          {lanes.map((lane) => {
            const id = laneId(lane)
            const shut = folded.includes(id)
            return (
              <section key={id} className={`lane${lane.epic ? '' : ' no-epic'}`}>
                <LaneHead lane={lane} folded={shut} onToggle={() => toggle(id)} />
                {!shut && (
                  <div className="lanebody">
                    {TASK_COLUMNS.map(([c]) => {
                      const tasks = cell(lane, c)
                      return (
                        <div key={c} className="column lanecol" data-column={c}
                          {...(MOVE_COLUMNS.some(([m]) => m === c) ? { onDragOver: (e) => e.preventDefault(), onDrop: dropOn(c) } : {})}>
                          {tasks.length ? tasks.map(card) : <p className="empty-cell">—</p>}
                        </div>
                      )
                    })}
                  </div>
                )}
              </section>
            )
          })}
          {lanes.length > 0 && <MarkerLegend />}
        </>
      )}
      {adding && (
        <NewTaskForm
          projects={projects}
          initialProject={project}
          onCancel={() => setAdding(false)}
          onCreated={async (key) => {
            setAdding(false)
            await load()
            announceChange()
            window.location.hash = taskHref(key)
          }}
        />
      )}
    </main>
  )
}
