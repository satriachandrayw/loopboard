import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Ellipsis, User } from 'lucide-react'
import { apiGet, apiPost, ApiError, AuthError } from '../api'
import AnswerBox from '../components/AnswerBox'
import BackLink from '../components/BackLink'
import NudgeBox from '../components/NudgeBox'
import Panel from '../components/Panel'
import PrList from '../components/PrList'
import { QueueBody, QueueForm } from '../components/RunnerQueue'
import TaskActivity from '../components/TaskActivity'
import TaskBrief from '../components/TaskBrief'
import { EpicChip, shortEpicKey } from '../components/TaskChips'
import TaskDetails from '../components/TaskDetails'
import TaskSidebar from '../components/TaskSidebar'
import TokenPrompt from '../components/TokenPrompt'
import { Sheet, SheetContent, SheetTitle } from '../components/ui/sheet'
import { prRepos } from '../activityRow'
import { agentMarker, shortTime } from '../brief'
import { announceChange, epicHref } from '../format'
import { projectBadgeColor } from '../labelColor'
import { keepShown, liveTask, useLiveRefresh } from '../liveRefresh'
import { navHref } from '../nav'
import { useNoteConfig } from '../noteLinks'
import { agentName, confirmHow, nudgeAgent, nudgeHint, nudgeShown } from '../nudge'
import { useBumpOn, useNudgeOn } from '../nudgeFlag'
import { actionsShown, menuShown, queueShown, REVIEW_KINDS, useQueue } from '../runnerQueue'
import { QUEUE, QUEUE_SOURCES } from '../runnerQueueCopy'
import { useApi } from '../useApi'
import { useWideRoot } from '../useWideRoot'
import type { ActivityRow, EpicDetailResponse, TaskDetailResponse } from '../types'
import './taskDetail.css'

const PAGE = 10
const CLOSED = new Set(['done', 'canceled'])

// The epic's title and goal (breadcrumb, Epic panel): one read per epic.
function useEpic(key: string | null) {
  const [epic, setEpic] = useState<EpicDetailResponse['epic'] | null>(null)
  useEffect(() => {
    if (!key) return
    let live = true
    apiGet<EpicDetailResponse>(`/api/epics/${encodeURIComponent(key)}`)
      .then((d) => { if (live) setEpic(d?.epic ?? null) })
      .catch(() => { if (live) setEpic(null) })
    return () => { live = false }
  }, [key])
  return key ? epic : null
}

const rowKey = (r: ActivityRow) => `${r.type}${r.id}`

// The task page in design F (docs/design-task-page-f.md): the brief, the question, the actions, the pull requests
// and the activity, with Decisions, Epic and Notes beside them when the page is wide (as rows when narrow), and every
// other property behind the `…` menu. `embedded`: inside the Needs you split, so a <section> and always one column.
export default function TaskDetail({ taskKey, embedded = false }: { taskKey: string; embedded?: boolean }) {
  const k = encodeURIComponent(taskKey)
  const [root, setRoot] = useState<HTMLElement | null>(null)
  const wide = useWideRoot(root) && !embedded
  // Sync changes (waiting_on flips, runner status changes, text changes at the source, filing clean-up) fold by
  // default; the activity's foot line shows them.
  const [sync, setSync] = useState(false)
  const changes = sync ? '&changes=all' : ''
  const firstPage = `/api/tasks/${k}?activity_limit=${PAGE}&activity_offset=0${changes}`
  const { data, setData, needsAuth, setNeedsAuth, error, setError, load } =
    useApi<TaskDetailResponse>(firstPage, 'Could not load the task.')
  const [earlier, setEarlier] = useState<ActivityRow[]>([])
  const [loadingEarlier, setLoadingEarlier] = useState(false)
  const [busy, setBusy] = useState(false)
  const [details, setDetails] = useState(false)
  const notes = useNoteConfig()
  const epic = useEpic(data?.epic_key ?? null)
  // The bump box (issue #30): while BUMP_AGENTS is on, every open task that waits on an agent loads its queue, record
  // or not; switched off, only a task with a runner, Paperclip or GitHub link does, as before.
  const agentTask = !!data && !CLOSED.has(data.status) && !!data.waiting_on?.startsWith('agent:')
  // A task waiting for his Confirm done reads the bump switch too, even with no agent named (issue #36): its box
  // then shows disabled with why.
  const confirmWait = !!data && data.status !== 'canceled' && data.flags.includes('awaiting_confirmation')
  const bumpOn = useBumpOn(agentTask || confirmWait)
  const queue = useQueue(taskKey, !!data && (data.links.some((l) => QUEUE_SOURCES.has(l.source)) || bumpOn))
  // The nudge (slice 3) shows only while the Worker switch is on; it is read only for a session that may send.
  const nudgeOn = useNudgeOn(!!queue.q?.can_send)

  // A quiet re-read of the first page (GitHub issue #35): the data is swapped in place, never cleared, so the scroll,
  // an opened row and typed text stay; rows that newer ones push off the first page stay with the earlier rows.
  const page0Now = useRef<ActivityRow[]>([])
  useLayoutEffect(() => { page0Now.current = data?.activity ?? [] }, [data])
  const reread = useCallback(async () => {
    try {
      const d = await apiGet<TaskDetailResponse>(firstPage)
      setEarlier((prev) => keepShown(page0Now.current, d?.activity ?? [], prev))
      setData(d)
      setError(null)
    } catch (e) {
      if (e instanceof AuthError) setNeedsAuth(true)
    }
  }, [firstPage, setData, setError, setNeedsAuth])
  const queueLoad = queue.load
  const refresh = useCallback(async () => { await reread(); announceChange() }, [reread])
  // Re-read when the tab shows again, and every LIVE_REFRESH_MS while something can still change by itself.
  useLiveRefresh(async () => { await reread(); await queueLoad() }, liveTask(data, queue.q))
  const act = async (path: string, body: unknown, failure: string) => {
    setBusy(true)
    try {
      await apiPost(`/api/tasks/${k}/${path}`, body)
      setError(null)
      await reread()
      announceChange()
    } catch (e) {
      if (e instanceof AuthError) setNeedsAuth(true)
      else setError(e instanceof ApiError && e.status === 403 ? 'Only a human can confirm a task is done.' : failure)
    } finally {
      setBusy(false)
    }
  }
  const sent = async () => { await queue.load(); await refresh() }

  if (needsAuth || queue.needsAuth) return <TokenPrompt onSaved={() => { queue.setNeedsAuth(false); void load() }} />
  const t = data
  const Root = embedded ? 'section' : 'main'
  const badge = t ? projectBadgeColor(t.project_key) : ''
  // Up from a task opened by a link: its epic, else its project's board.
  const parent = t ? (t.epic_key ? epicHref(t.epic_key) : navHref({ screen: 'board', project: t.project_key }))
    : error ? navHref({ screen: 'board' }) : null
  const page0: ActivityRow[] = t?.activity ?? (t?.events ?? []).map((e) => ({ type: 'event' as const, ...e }))
  const seen = new Set(page0.map(rowKey))
  const rows = [...page0, ...earlier.filter((r) => !seen.has(rowKey(r)))]
  const total = t?.activity_total ?? rows.length
  const loadEarlier = async () => {
    setLoadingEarlier(true)
    try {
      const older = await apiGet<TaskDetailResponse>(`/api/tasks/${k}?activity_limit=${PAGE}&activity_offset=${rows.length}${changes}`)
      setEarlier((prev) => [...prev, ...(older.activity ?? [])])
    } catch (e) {
      if (e instanceof AuthError) setNeedsAuth(true)
    } finally {
      setLoadingEarlier(false)
    }
  }
  const awaiting = !!t && t.status !== 'canceled' && t.flags.includes('awaiting_confirmation')
  const confirmBtn = (
    <button type="button" className="btn" disabled={busy}
      onClick={() => void act('confirm-done', undefined, 'Confirm failed.')}>Confirm done</button>
  )
  const ask = t?.ask && t.ask.ask_kind !== 'release' ? t.ask : null
  const askedAt = ask?.decision?.asked_at ?? null
  const q = queueShown(queue.q) ? queue.q : null
  const review = q?.review && q.can_send ? {
    pr: q.review.pr,
    actions: (
      <>
        <QueueForm taskKey={taskKey} kinds={REVIEW_KINDS} label="Review actions" onSent={sent} onAuth={() => queue.setNeedsAuth(true)} />
        <p className="td-none pr-goes">{QUEUE.reviewGoesTo(q.review)}</p>
      </>
    ),
  } : null
  const sidebar = t && <TaskSidebar task={t} epic={epic} notes={notes} layout={wide ? 'side' : 'rows'} />
  // The nudge (slice 3), only while the Worker switch is on: its box replaces the actions panel (Send back and Ask for
  // revision), and the task's other actions (Ask to validate, Cancel) move into the Details sheet. Switched off, the
  // page is the one before the nudge.
  // A bump-box state (no record, or no runner) shows only on an open task, whatever the Worker read says.
  const nudge = nudgeShown(nudgeOn, q) && (agentTask || (awaiting && bumpOn) || !(q.unlinked || q.no_runner)) ? q : null
  const marker = t ? agentMarker(t.links, t.agent_state) : null
  const agent = nudge ? nudgeAgent(marker, nudge) : ''
  // Waiting for his Confirm done with the box shown and the bump box on too (issue #36): the box asks what is missing,
  // and the card's line says where it goes. With either switch off, the page is the one before.
  const missing = awaiting && bumpOn && !!nudge
  const how = missing && ask?.ask_kind === 'confirm' ? confirmHow(nudge, agent) : null
  const shownAsk = ask && how ? { ...ask, answer_how: how } : ask

  return (
    <Root className="screen task-detail task-page" ref={setRoot}>
      <header className="td-head tp-bar">
        {!embedded && <BackLink parent={parent} compact />}
        {t && (
          <nav className="tp-crumbs" aria-label="Breadcrumb">
            <span className="tp-proj">{t.project_key}</span>
            {t.epic_key && (
              <>
                <span className="tp-sep" aria-hidden="true">/</span>
                <a className="td-epic" href={epicHref(t.epic_key)}>
                  <span className="ekey">{shortEpicKey(t.epic_key)}</span>
                  {epic?.title && <span className="etitle">{epic.title}</span>}
                </a>
              </>
            )}
            <span className="tp-sep" aria-hidden="true">/</span>
            <span className="tp-key">{t.key}</span>
          </nav>
        )}
        {t && (
          <button type="button" className="tp-more" aria-label="Details" aria-haspopup="dialog" onClick={() => setDetails(true)}>
            <Ellipsis aria-hidden="true" />
          </button>
        )}
      </header>
      {error && <p className="error tp-error" role="alert">{error}</p>}
      {t && (
        <div className={`tp-cols${wide ? ' wide' : ''}`}>
          <div className="tp-main">
            <h1 className="td-title">{t.summary}</h1>
            <TaskBrief task={t} narrow={!wide} />
            {shownAsk && (
              <AnswerBox ask={shownAsk} action={awaiting && confirmBtn} controls={!embedded} compact={!wide && !embedded} title={
                <><User aria-hidden="true" />{['Waiting on you', shownAsk.reply_code, askedAt ? shortTime(askedAt) : null]
                  .filter(Boolean).join(' · ')}</>
              } />
            )}
            {nudge && (
              <NudgeBox taskKey={taskKey} q={nudge} agent={agent} hint={nudgeHint(marker, nudge, agent, t.links)} compact={!!ask}
                offerContinue={bumpOn && t.stalled && !awaiting} missing={missing} onSent={sent}
                onAuth={() => queue.setNeedsAuth(true)} />
            )}
            {!nudge && actionsShown(q) && (
              <Panel title={QUEUE.heading} className="td-actions">
                <div className="panel-body runner-queue">
                  <QueueBody taskKey={taskKey} q={q} part="task" onSent={sent} onAuth={() => queue.setNeedsAuth(true)} />
                </div>
              </Panel>
            )}
            <PrList links={t.links} review={review} />
            {!wide && sidebar}
            <TaskActivity rows={rows} total={total} narrow={!wide} repos={prRepos(t.links)} agent={agentName(marker)}
              loading={loadingEarlier} onEarlier={() => void loadEarlier()}
              syncHidden={t.sync_hidden ?? 0} showingSync={sync} onSyncChanges={(show) => { setEarlier([]); setSync(show) }}
              ask={ask?.reply_code ? { code: ask.reply_code, at: askedAt } : null} />
          </div>
          {wide && <aside className="tp-side" aria-label="Decisions, epic and notes">{sidebar}</aside>}
        </div>
      )}
      {t && (
        <Sheet open={details} onOpenChange={setDetails}>
          <SheetContent side="right" className="td-sheet td-details-sheet task-detail w-full sm:max-w-[480px]" aria-describedby={undefined}>
            <SheetTitle className="sr-only">Details</SheetTitle>
            <TaskDetails task={t} badge={badge} notes={notes} busy={busy} act={act} onChanged={refresh}
              onAuth={() => setNeedsAuth(true)} confirmBtn={confirmBtn}
              epicChip={t.epic_key && (
                <a className="td-epic" href={epicHref(t.epic_key)}>
                  <EpicChip epicKey={t.epic_key} title={epic?.title ?? t.epic_key} color={badge} />
                </a>
              )} />
            {nudge && menuShown(nudge) && (
              <Panel title={QUEUE.heading} className="td-actions td-menu-queue">
                <div className="panel-body runner-queue">
                  <QueueBody taskKey={taskKey} q={nudge} part="menu" onSent={sent} onAuth={() => queue.setNeedsAuth(true)} />
                </div>
              </Panel>
            )}
          </SheetContent>
        </Sheet>
      )}
    </Root>
  )
}
