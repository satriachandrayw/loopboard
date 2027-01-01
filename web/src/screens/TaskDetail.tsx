import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { User } from 'lucide-react'
import { askedBy, shownAnswers } from '../cardAnswer'
import { codeName } from '../decisionCopy'
import { apiGet, apiPost, ApiError, AuthError } from '../api'
import AnswerBox from '../components/AnswerBox'
import BackLink from '../components/BackLink'
import CopyLink from '../components/CopyLink'
import PaperNote from '../components/PaperNote'
import { QuestionMessages } from '../components/QuestionAnswer'
import PrList from '../components/PrList'
import { QuietNote } from '../components/QuietSources'
import TaskActivity from '../components/TaskActivity'
import TaskBrief from '../components/TaskBrief'
import { EpicChip, shortEpicKey } from '../components/TaskChips'
import TaskActions from '../components/TaskActions'
import TaskDetails from '../components/TaskDetails'
import TaskSidebar from '../components/TaskSidebar'
import TokenPrompt from '../components/TokenPrompt'
import { prRepos } from '../activityRow'
import { agentMarker, pendingHoldsNext, shortTime } from '../brief'
import { announceChange, epicHref, taskHref } from '../format'
import { projectBadgeColor } from '../labelColor'
import { keepShown, liveTask, useLiveRefresh } from '../liveRefresh'
import { navHref } from '../nav'
import { useNoteConfig } from '../noteLinks'
import { askedInWords, orderAsks } from '../openAsks'
import { useNamePage } from '../pageName'
import { agentName, confirmHow, nudgeAgent, nudgeHint, nudgeShown } from '../nudge'
import { useBumpOn, useFlagsSettled, useNudgeOn } from '../nudgeFlag'
import { paperPanels, sentWithFault } from '../paperNote'
import { pendingSends } from '../pendingSend'
import { queueShown, useQueue } from '../runnerQueue'
import { NOBODY, QUEUE } from '../runnerQueueCopy'
import { taskActions } from '../taskActions'
import { useApi } from '../useApi'
import { useWideRoot } from '../useWideRoot'
import type { ActivityRow, Ask, EpicDetailResponse, TaskDetailResponse } from '../types'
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
// and the activity, with Details, Decisions, Epic and Notes beside them when the page is wide (as rows when narrow).
// The actions (loopboard#55, design A3) are one panel under the brief, and the details a panel on the page: no `…`
// button and no sheet. `embedded`: inside the Needs you split, so a <section> and always one column.
// `onAnswered`: an answer was sent from here, in words when it says who got it (the Needs you list takes the row off).
export default function TaskDetail({ taskKey, embedded = false, onAnswered }: { taskKey: string; embedded?: boolean; onAnswered?: (said?: string) => void }) {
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
  // The asks he answered on this page, as they were when he answered (loopboard#58): their cards stay.
  const [answeredHere, setAnsweredHere] = useState<Record<string, Ask>>({})
  const notes = useNoteConfig()
  const epic = useEpic(data?.epic_key ?? null)
  // The bump box (issue #30): while BUMP_AGENTS is on, every open task that waits on an agent loads its queue, record
  // or not; switched off, only a task with a runner, Paperclip or GitHub link does, as before.
  const agentTask = !!data && !CLOSED.has(data.status) && (!!data.waiting_on?.startsWith('agent:') || !!data.not_started)
  // A task waiting for his Confirm done reads the bump switch too, even with no agent named (issue #36): its box
  // then shows disabled with why.
  const confirmWait = !!data && data.status !== 'canceled' && data.flags.includes('awaiting_confirmation')
  const bumpOn = useBumpOn(agentTask || confirmWait)
  const queue = useQueue(taskKey, !!data && (data.links.some((l) => l.acts) || bumpOn))
  // The nudge (slice 3) shows only while the Worker switch is on; it is read only for a session that may send.
  const nudgeOn = useNudgeOn(!!queue.q?.can_send)
  // The actions show once what they depend on has answered: the switches and the queue.
  const flagsFor = agentTask || confirmWait || !!queue.q?.can_send ? `${agentTask || confirmWait}:${!!queue.q?.can_send}` : null
  const settled = useFlagsSettled(flagsFor) && queue.settled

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
  // A question's own card has no agent and no actions: its page opens the open task it is about (loopboard#108).
  const work = embedded ? undefined : data?.work_key
  useEffect(() => { if (work) window.location.replace(taskHref(work)) }, [work])
  useNamePage('task', taskKey, data?.key, embedded || work || needsAuth ? null : data?.summary)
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
  const ask = t?.ask && t.ask.ask_kind !== 'release' ? t.ask : null
  const askedAt = ask?.decision?.asked_at ?? null
  const q = queueShown(queue.q) ? queue.q : null
  // His Merge, Close or Send back still with the agent (loopboard#57): their PRs read `Merge sent`, not Your review.
  const sentPrs = q ? pendingSends(q.messages) : []
  const sidebar = t && <TaskSidebar task={t} epic={epic} notes={notes} layout={wide ? 'side' : 'rows'} />
  // The nudge (slice 3), only while the Worker switch is on: a note opened in place by the actions panel's Nudge, which
  // also carries what Send back and Ask for revision said (loopboard#55). A bump-box state (no record, or no runner)
  // shows only on an open task, whatever the Worker read says.
  const nudge = nudgeShown(nudgeOn, q) && (agentTask || (awaiting && bumpOn) || !!q.note || !(q.unlinked || q.no_runner)) ? q : null
  const marker = t ? agentMarker(t.links, t.agent_state) : null
  // Who the actions reach: the agent the links name, else the one the queue or the task waits on, else the runner.
  const waitAgent = t?.waiting_on?.startsWith('agent:') ? t.waiting_on.slice('agent:'.length) : null
  const agent = nudgeAgent(marker, q ? { runner: q.runner, agent: q.note?.agent ?? q.agent ?? waitAgent } : waitAgent ? { runner: null, agent: waitAgent } : null)
  // Waiting for his Confirm done with the box shown and the bump box on too (issue #36): the note asks what is missing.
  const missing = awaiting && bumpOn && !!nudge
  const noteHint = t && nudge && (nudge.note || !nudge.no_runner) ? nudgeHint(marker, nudge, agent, t.links) : null
  const plan = t && settled ? taskActions({ task: t, q, nudgeOn, bumpOn, agent, hasAgent: !!marker?.agent || !!waitAgent || (!!t.not_started && !!q?.agent),
    hint: noteHint }) : null
  // A computed question (the PR's review, his Confirm done) is the actions panel itself: its heading carries the
  // review's question and its buttons answer it, so no second card asks it. A decision asked in words keeps its card.
  // A Merge, Close or Send back already with the agent (loopboard#57) answered that computed question: no card asks it.
  const folded = !!ask?.auto && (!!plan?.you || !!plan?.pending)
  const oneAsk = folded ? null : ask && missing && ask.ask_kind === 'confirm' ? { ...ask, answer_how: confirmHow(nudge, agent) ?? ask.answer_how } : ask
  // Every open decision at once (loopboard#58), each its own card with its own form, oldest asked first; one asked
  // in the Merge panel stays there. One he answered on this page keeps its card (and its Answered line) until he
  // leaves, so the cards under his finger do not jump when the page re-reads. An older server sends no list: `ask`.
  // Until the actions settle, every follow-up question the task carries counts as the Merge panel's.
  const follow = new Set<string>(plan ? plan.follow.map((d) => d.reply_code) : (t?.follow_ups ?? []).map((d) => d.reply_code))
  // The server sends `open_asks` only while one is open; after his last answer here it is gone, and the list is empty.
  const serverAsks = t?.open_asks ?? (Object.keys(answeredHere).length ? [] : null)
  const decisionAsks = serverAsks ? orderAsks([...serverAsks, ...Object.values(answeredHere)
    .filter((a) => !serverAsks.some((o) => o.reply_code === a.reply_code))]).filter((a) => !follow.has(a.reply_code!)) : null
  // Answered here, unless the question is open again since (loopboard#73: the answer was not sent).
  const answeredNow = (a: Ask) => !!a.reply_code && a.reply_code in answeredHere
    && (a.decision?.seq ?? 0) <= (answeredHere[a.reply_code].decision?.seq ?? 0)
  const fault = sentWithFault(q)
  const cardAnswers = shownAnswers(q, new Set((serverAsks ?? []).map((a) => a.reply_code)))
  const listed = new Set((decisionAsks ?? []).map((a) => a.reply_code))
  const shownAsk = oneAsk && !(oneAsk.reply_code && (listed.has(oneAsk.reply_code) || (decisionAsks && oneAsk.decision?.status === 'open')))
    ? oneAsk : null
  const askTitle = (a: Ask, i: number, n: number) => (
    <><User aria-hidden="true" />{[answeredNow(a) ? 'Answered here' : a.optional ? 'Optional' : a.waits_for ? 'For later' : 'Waiting on you', codeName(a.reply_code, a.decision?.answer_at),
      a.decision?.asked_at ? shortTime(a.decision.asked_at) : null, n > 1 ? `${i + 1} of ${n}` : null]
      .filter(Boolean).join(' · ')}</>
  )
  const details = t && (
    <TaskDetails task={t} badge={badge} notes={notes} onChanged={refresh} onAuth={() => setNeedsAuth(true)}
      epicChip={t.epic_key && (
        <a className="td-epic" href={epicHref(t.epic_key, epic?.title)}>
          <EpicChip epicKey={t.epic_key} title={epic?.title ?? t.epic_key} color={badge} />
        </a>
      )} />
  )

  const cards = t && (
    <>
      {shownAsk && (
        <AnswerBox ask={shownAsk} here={t.key} subject={{ kind: 'task', key: t.key }} compact={!wide}
          onAnswered={(said) => { onAnswered?.(said); void reread(); void queueLoad() }} title={
          <><User aria-hidden="true" />{[shownAsk.optional ? 'Optional' : shownAsk.waits_for ? 'For later' : 'Waiting on you', askedInWords(shownAsk) ? null : codeName(shownAsk.reply_code, shownAsk.decision?.answer_at), askedAt ? shortTime(askedAt) : null]
            .filter(Boolean).join(' · ')}</>
        } />
      )}
      {decisionAsks?.map((a, i) => (
        <AnswerBox key={a.reply_code} ask={a} here={t.key} subject={{ kind: 'task', key: t.key }}
          compact={!wide} title={askTitle(a, i, decisionAsks.length)}
          onAnswered={() => {
            onAnswered?.()
            setAnsweredHere((prev) => ({ ...prev, [a.reply_code!]: a }))
            void reread()
            void queueLoad()
          }} />
      ))}
      <QuestionMessages messages={t.question_messages} open={[shownAsk?.question ?? null, ...(decisionAsks ?? []).map((a) => a.question)]} />
    </>
  )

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
                <a className="td-epic" href={epicHref(t.epic_key, epic?.title)}>
                  <span className="ekey">{shortEpicKey(t.epic_key)}</span>
                  {epic?.title && <span className="etitle">{epic.title}</span>}
                </a>
              </>
            )}
            <span className="tp-sep" aria-hidden="true">/</span>
            <span className="tp-key">{t.key}</span>
          </nav>
        )}
        {t && <CopyLink href={taskHref(t.key, t.summary)} />}
      </header>
      {error && <p className="error tp-error" role="alert">{error}</p>}
      {t && (
        <div className={`tp-cols${wide ? ' wide' : ''}`}>
          <div className="tp-main">
            <h1 className="td-title">{t.summary}</h1>
            <QuietNote task={t} />
            {/* Beside the Needs you list his answer comes first, so its button is in sight (loopboard#130). */}
            {embedded && cards}
            <TaskBrief asked={embedded ? 'above' : 'below'} task={t} narrow={!wide} pending={plan?.pending ?? null} sent={sentPrs} />
            {!embedded && cards}
            {plan && (
              <TaskActions taskKey={taskKey} task={t} plan={plan} question={plan.review && plan.you && !plan.follow.length ? (folded ? ask!.question : QUEUE.mergeAsk(plan.review.pr)) : null}
                q={nudge} agent={agent} nudgeHint={nudge?.note ? noteHint : plan.hint} offerContinue={bumpOn && t.stalled && !awaiting} missing={missing}
                busy={busy} act={act} proof={!embedded} onSent={sent} onAuth={() => queue.setNeedsAuth(true)} />
            )}
            {cardAnswers.map((m) => (
              <PaperNote key={m.command ?? m.id} note={m} issueUrl={(m.source ? askedBy(t.decisions, m.decision_code)?.answer_at?.url : q?.source_url) ?? null}
                asked={askedBy(t.decisions, m.decision_code)} />
            ))}
            {fault && <PaperNote key={fault.command} note={fault} issueUrl={q?.source_url ?? null} agent={agent === NOBODY ? undefined : agent}
              again={q?.can_send ? async () => {
                await apiPost(`/api/tasks/${encodeURIComponent(taskKey)}/messages`, { kind: fault.kind, ...(fault.text ? { text: fault.text } : {}) })
                await sent()
              } : undefined} />}
            {paperPanels(q).map((m) => <PaperNote key={m.id} note={m} issueUrl={q?.note?.url ?? q?.source_url ?? null} />)}
            <PrList links={t.links} sent={sentPrs} />
            {!wide && details}
            {!wide && sidebar}
            <TaskActivity rows={rows} total={total} narrow={!wide} repos={prRepos(t.links)} agent={agentName(marker)}
              loading={loadingEarlier} onEarlier={() => void loadEarlier()}
              syncHidden={t.sync_hidden ?? 0} showingSync={sync} onSyncChanges={(show) => { setEarlier([]); setSync(show) }}
              // Not the review his Merge, Close or Send back already answered (loopboard#57): nothing waits on him above.
              ask={ask?.reply_code && !ask.optional && !pendingHoldsNext(t, plan?.pending ?? null) ? { code: ask.reply_code, at: askedAt, in: ask.decision?.answer_at?.source } : null} />
          </div>
          {wide && <aside className="tp-side" aria-label="Details, decisions, epic and notes">{details}{sidebar}</aside>}
        </div>
      )}
    </Root>
  )
}
