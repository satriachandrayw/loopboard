import { useEffect, useState } from 'react'
import { apiGet, apiPut, ApiError, AuthError } from '../api'
import { DECISION_PICK_LABEL, DECISION_STATUS_TEXT } from '../decisionCopy'
import { ageSince } from '../format'
import type { Decision, Project, TasksBoardResponse } from '../types'
import './DecisionFile.css'

interface Props {
  decision: Decision
  projects: Project[] | null
  onFiled: (replyCode: string) => void
  onAuth: () => void
}

interface TaskOption { key: string; label: string }

const isPicked = (option: string, pick: string | null) =>
  !!pick && (option === pick || option.toLowerCase().startsWith(`${pick.toLowerCase()})`))

// One unsorted decision with its filing form. The selects are local state; only File writes.
export default function DecisionFile({ decision: d, projects, onFiled, onAuth }: Props) {
  const [project, setProject] = useState('')
  const [task, setTask] = useState('')
  const [tasks, setTasks] = useState<TaskOption[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setTask('')
    setTasks([])
    if (!project) return
    let live = true
    apiGet<TasksBoardResponse>(`/api/projects/${encodeURIComponent(project)}/tasks`)
      .then((b) => {
        if (!live) return
        const lanes = Array.isArray(b?.lanes) ? b.lanes : []
        const out: TaskOption[] = []
        for (const l of lanes) {
          if (l.epic) out.push({ key: l.epic.key, label: `${l.epic.key} · ${l.epic.title}` })
          for (const t of Object.values(l.tasks ?? {}).flat()) out.push({ key: t.key, label: `${t.key} · ${t.summary}` })
        }
        setTasks(out)
      })
      .catch(() => { /* the task is optional: no list, file to the project */ })
    return () => { live = false }
  }, [project])

  const file = async () => {
    if (!project || busy) return
    setBusy(true)
    setError(null)
    try {
      await apiPut(`/api/decisions/${encodeURIComponent(d.reply_code)}/link`, task ? { project_key: project, task_key: task } : { project_key: project })
      onFiled(d.reply_code)
    } catch (e) {
      if (e instanceof AuthError) onAuth()
      else if (e instanceof ApiError && e.status === 403) setError('Filing needs a signed-in session. Nothing changed.')
      else setError('Nothing changed.')
      setBusy(false)
    }
  }

  const options = d.options ?? []
  const asked = ageSince(d.asked_at)
  return (
    <li className={`card urow decision${d.status === 'moot' ? ' moot' : ''}`}>
      <div className="h">
        <span className="key">{d.reply_code}</span>
        <span className={`status st-${d.status}`}>{DECISION_STATUS_TEXT[d.status] ?? d.status}</span>
        {asked && <span className="meta">{`Asked ${asked}`}</span>}
      </div>
      <p className="ti">{d.question}</p>
      {options.length > 0 && (
        <ul className="options">
          {options.map((o) => (
            <li key={o} className={isPicked(o, d.pick) ? 'picked' : undefined}>
              {isPicked(o, d.pick) ? `${DECISION_PICK_LABEL}: ${o}` : o}
            </li>
          ))}
        </ul>
      )}
      {d.pick && options.length === 0 && <p className="s">{`${DECISION_PICK_LABEL}: ${d.pick}`}</p>}
      {d.answer && <p className="s answer">{d.answer}</p>}
      <div className="btns dfile">
        <select aria-label="Project" value={project} disabled={busy} onChange={(e) => setProject(e.target.value)}>
          <option value="">Choose a project</option>
          {(projects ?? []).map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
        </select>
        <select aria-label="Task (optional)" value={task} disabled={busy || !project} onChange={(e) => setTask(e.target.value)}>
          <option value="">Task (optional)</option>
          {tasks.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
        </select>
        <button type="button" className="btn" disabled={!project || busy} onClick={() => void file()}>File</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </li>
  )
}
