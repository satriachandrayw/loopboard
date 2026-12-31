import { useCallback, useEffect, useRef, useState } from 'react'
import { Bot, Package, Plug } from 'lucide-react'
import type { DragEvent } from 'react'
import { apiGet, apiPatch, AuthError } from '../api'
import { usePhoneView } from '../boardList'
import { EpicsList, ViewSwitch } from '../components/BoardList'
import Column from '../components/Column'
import NewEpicForm from '../components/NewEpicForm'
import ProjectBar from '../components/ProjectBar'
import { QuietBar } from '../components/QuietSources'
import TokenPrompt from '../components/TokenPrompt'
import { announceChange, epicHref, isOpenItem, nowSeconds } from '../format'
import { useLiveRefresh } from '../liveRefresh'
import { usePlugins } from '../plugins/on'
import { useProjects, useRoute, withProject } from '../project'
import TasksBoard from './TasksBoard'
import { navHref } from '../nav'
import { anyReported, useSources } from '../sources'
import { useBottomNav, useNarrow } from '../useNarrow'
import type { BoardResponse, UnfiledRow } from '../types'

function EmptyBoard({ project, onNew }: { project: string; onNew: () => void }) {
  const [open, setOpen] = useState<number | null>(null)
  useEffect(() => {
    let live = true
    apiGet<UnfiledRow[]>(withProject('/api/unfiled', project))
      .then((rows) => { if (live && Array.isArray(rows)) setOpen(rows.filter(isOpenItem).length) })
      .catch(() => {})
    return () => { live = false }
  }, [project])
  return (
    <section className="empty panel">
      <h1 className="t">No epics yet</h1>
      <p className="s">
        {open == null ? 'Counting unfiled items…' : `${open} open unfiled ${open === 1 ? 'item' : 'items'} waiting to be filed.`}
      </p>
      <div className="btns">
        <a className="btn" href="#/inbox?tab=unfiled">File them →</a>
        <button type="button" className="btn g" onClick={onNew}>+ New epic</button>
      </div>
    </section>
  )
}

// The epics board; with an epic in the URL, that epic's task board.
export default function Board({ notLive }: { notLive?: number | null }) {
  return useRoute().epic ? <TasksBoard /> : <EpicsBoard notLive={notLive} />
}

function EpicsBoard({ notLive }: { notLive?: number | null }) {
  const { project } = useRoute()
  const projects = useProjects()
  const [waiting, setWaiting] = useState('')
  const [data, setData] = useState<BoardResponse | null>(null)
  const [needsAuth, setNeedsAuth] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tab, setTab] = useState(0)
  const [creating, setCreating] = useState(false)
  const narrow = useNarrow()
  const bottom = useBottomNav()
  const reported = anyReported(useSources())
  const plugins = usePlugins()
  const [view, setView] = usePhoneView()
  const list = narrow && view === 'list'
  // Only the newest request may set state.
  const seq = useRef(0)

  const load = useCallback(async () => {
    const q = new URLSearchParams()
    if (project) q.set('project', project)
    if (waiting) q.set('waiting_on', waiting)
    const qs = q.toString()
    const n = ++seq.current
    try {
      const d = await apiGet<BoardResponse>('/api/board' + (qs ? `?${qs}` : ''))
      if (n !== seq.current) return
      setData(d)
      setNeedsAuth(false)
      setError(null)
    } catch (e) {
      if (n !== seq.current) return
      if (e instanceof AuthError) setNeedsAuth(true)
      else setError('Could not load the board.')
    }
  }, [project, waiting])

  useEffect(() => {
    void load()
  }, [load])
  // Back on the tab: a quiet re-read (#35); the cards stay until it lands.
  useLiveRefresh(load)

  const move = async (key: string, column: string) => {
    try {
      await apiPatch(`/api/epics/${encodeURIComponent(key)}`, { manual_column: column })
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
    const from = e.dataTransfer.getData('application/x-loopboard-column')
    if (key && from === 'backlog' && target === 'todo') void move(key, 'todo')
  }

  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />

  const now = nowSeconds()
  const cols = Array.isArray(data?.columns) ? data.columns : []
  const empty = data != null && !waiting && cols.every((c) => c.count === 0)
  // The bottom bar has no room for a plugin's page either: a line of its own on the phone, beside Sources on a tablet.
  const pluginChips = !bottom || project ? [] : plugins.map(({ id, name, icon: Icon }) => (
    <a key={id} className="chip plugin-link" href={navHref({ screen: 'plugin', key: id })}><Icon aria-hidden="true" />{name}</a>))
  const shown = narrow ? cols.slice(tab, tab + 1) : cols

  return (
    <main className="screen board">
      {/* A project's board carries the project bar (navigation D2); All work has none. */}
      {project && <ProjectBar project={project} name={projects?.find((p) => p.key === project)?.name} screen="board" />}
      {narrow && <div className="top board-top"><h1 className="t">Board</h1><ViewSwitch view={view} onChange={setView} /></div>}
      {narrow && pluginChips.length > 0 && <div className="filters plugin-line">{pluginChips}</div>}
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
        <button type="button" className="btn" onClick={() => setCreating(true)}>+ New epic</button>
        {/* The bottom bar has no room for a fifth tab, so on phones and tablets Sources, Not live yet and For agents open from here. */}
        {bottom && !project && <a className="chip not-live-link" href={navHref({ screen: 'not-live' })}><Package aria-hidden="true" />{`Not live yet${notLive ? ` ${notLive}` : ''}`}</a>}
        {bottom && reported && <a className="chip sources-link" href={navHref({ screen: 'sources' })}><Plug aria-hidden="true" />Sources</a>}
        {!narrow && pluginChips}
        {bottom && <a className="chip gaps-link" href={navHref({ screen: 'gaps' })}><Bot aria-hidden="true" />For agents</a>}
      </div>
      <QuietBar />
      {error && <p className="error" role="alert">{error}</p>}
      {empty ? (
        <EmptyBoard project={project} onNew={() => setCreating(true)} />
      ) : (
        <>
          {list ? (
            // Phone (#52): one list grouped by column, or the column tabs when he picks Board.
            <EpicsList columns={cols} nowSeconds={now} onMove={move} />
          ) : (
            <>
              {narrow && (
                <div role="tablist" className="stabs">
                  {cols.map((c, i) => (
                    <button key={c.column} type="button" role="tab" aria-selected={i === tab}
                      className={i === tab ? 'on' : undefined} onClick={() => setTab(i)}>
                      {`${c.label} ${c.count}`}
                    </button>
                  ))}
                </div>
              )}
              <div className="columns">
                {shown.map((c) => (
                  <Column key={c.column} data={c} nowSeconds={now} onMove={move} onDropCard={dropOn(c.column)} />
                ))}
              </div>
            </>
          )}
        </>
      )}
      {creating && (
        <NewEpicForm
          projects={projects}
          initialProject={project}
          onCancel={() => setCreating(false)}
          onCreated={(key) => {
            setCreating(false)
            announceChange()
            window.location.hash = epicHref(key)
          }}
        />
      )}
    </main>
  )
}
