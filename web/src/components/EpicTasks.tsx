import { codeName } from '../decisionCopy'
import { useId, useState } from 'react'
import { Bot, ChevronDown, ChevronRight, Plus } from 'lucide-react'
import { COLUMN_WORD, type EpicTask, GROUP_WORD, GROUPS, type QuestionLine, shortKey, statusCounts } from '../epicPage'
import { nowSeconds, taskHref } from '../format'
import { rowAgent, rowSign } from '../rowSign'
import ColumnIcon from './ColumnIcon'
import Panel from './Panel'
import { QuietMark } from './QuietSources'
import RowSign from './RowSign'

// One task: its status word (a pill), its summary, its key, the agent on it and its sign (#37), all one link to
// the task. On a narrow page the summary leads and the rest sits on the line under it, with the key's number only.
function TaskRow({ task: t, narrow, now, lines = [] }: { task: EpicTask; narrow: boolean; now: number; lines?: QuestionLine[] }) {
  const id = useId()
  const sign = rowSign(t, now)
  const agent = rowAgent(t, now)
  // The sign already names the agent (`Not running · Coder`, `Delivered to Coder`): the name shows once.
  const named = !!agent && !!sign?.text.includes(agent)
  const pill = (
    <span className={`et-pill st-${t.status}`} id={`${id}-p`}><ColumnIcon column={t.status} />{COLUMN_WORD[t.status] ?? t.status}</span>
  )
  return (
    <li className="et-row" data-key={t.key}>
      {/* Named by its summary; the status word, key, agent and sign describe it. */}
      <a className={`et-link${narrow ? ' narrow' : ''}`} href={taskHref(t.key, t.summary)} aria-labelledby={`${id}-s`}
        aria-describedby={`${id}-p ${id}-m`}>
        {!narrow && pill}
        <span className="et-body">
          <span className="et-summary" id={`${id}-s`}>{t.summary}</span>
          <span className="et-meta" id={`${id}-m`}>
            {narrow && pill}
            <span className="et-key">{narrow ? shortKey(t.key) : t.key}</span>
            {agent && !named && <span className="et-agent"><Bot aria-hidden="true" />{agent}</span>}
            <RowSign sign={sign} />
            <QuietMark task={t} />
          </span>
          {/* Its open questions (loopboard#57): the ones its summary is not, including the questions its agent asked
              after his Merge, whose own rows fold into this one. The page says each once, here. */}
          {lines.map((l) => <span key={l.code ?? l.text} className={`et-ask${l.optional ? ' quiet' : ''}`}>{l.code ? `${codeName(l.code)}${l.optional ? ' (optional)' : ''}: ${l.text}` : l.text}</span>)}
        </span>
        <ChevronRight className="et-chev" aria-hidden="true" />
      </a>
    </li>
  )
}

// A group's head: its word and count; a folding group (Done, Backlog, Closed) is a button that opens it.
function GroupHead({ word, n, open, onToggle }: { word: string; n: number; open?: boolean; onToggle?: () => void }) {
  if (!onToggle) return <li className="et-group"><span>{word}</span><span className="et-n">{n}</span></li>
  const Chev = open ? ChevronDown : ChevronRight
  return (
    <li className="et-group">
      <button type="button" className="et-fold" aria-expanded={open} onClick={onToggle}>
        <Chev aria-hidden="true" /><span>{word}</span>
      </button>
      <span className="et-n">{n}</span>
    </li>
  )
}

// The epic's tasks (issue #40), grouped by status in the board's order. Open tasks show; the quiet board's Backlog
// (todo tasks with no question and no goal) and Done fold behind their counts. Tasks whose issue, pull request or card was
// closed without being done (loopboard#66) fold last, in no count but their own. Tasks canceled here never list.
export default function EpicTasks({ tasks, closed = [], done, total, narrow = false, onAdd, lines, now = nowSeconds() }: {
  tasks: EpicTask[]; closed?: EpicTask[]; done: number; total: number; narrow?: boolean; onAdd: () => void
  lines?: Map<string, QuestionLine[]> // each row's open questions (questionPlaces)
  now?: number
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const counts = statusCounts(tasks)
  const aside = GROUPS.filter((g) => counts[g]).map((g) => `${GROUP_WORD[g]} ${counts[g]}`).join(' · ')
  const backlog = tasks.filter((t) => t.in_backlog && t.status !== 'done')
  const fold = (id: string) => () => setOpen((o) => ({ ...o, [id]: !o[id] }))
  const rows = (ts: EpicTask[]) => ts.map((t) => <TaskRow key={t.id} task={t} narrow={narrow} now={now} lines={lines?.get(t.key)} />)
  return (
    <Panel title={`Tasks · ${done} of ${total} done`} aside={aside || undefined} className="epic-tasks">
      <ul className="et-list">
        {(['todo', 'in_progress', 'review'] as const).map((g) => {
          const ts = tasks.filter((t) => t.status === g && !t.in_backlog)
          return ts.length ? [<GroupHead key={g} word={GROUP_WORD[g]} n={ts.length} />, ...rows(ts)] : null
        })}
        {backlog.length > 0 && [
          <GroupHead key="backlog" word="Backlog" n={backlog.length} open={!!open.backlog} onToggle={fold('backlog')} />,
          ...(open.backlog ? rows(backlog) : []),
        ]}
        {counts.done > 0 && [
          <GroupHead key="done" word="Done" n={counts.done} open={!!open.done} onToggle={fold('done')} />,
          ...(open.done ? rows(tasks.filter((t) => t.status === 'done')) : []),
        ]}
        {closed.length > 0 && [
          <GroupHead key="closed" word="Closed, not done" n={closed.length} open={!!open.closed} onToggle={fold('closed')} />,
          ...(open.closed ? rows(closed) : []),
        ]}
      </ul>
      {tasks.length + closed.length === 0 && <p className="panel-body td-none">No tasks yet.</p>}
      <button type="button" className="panel-more et-add" onClick={onAdd}><Plus aria-hidden="true" />Add task</button>
    </Panel>
  )
}
