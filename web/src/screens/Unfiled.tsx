import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { apiGet, apiPost, AuthError } from '../api'
import { FormatChip } from '../components/ChangeType'
import DecisionFile from '../components/DecisionFile'
import { AutoFilings, EpicProposals, ItemSuggestionLine, QuestionSuggestions, TaskSuggestions } from '../components/FilingSuggestions'
import { useAct, useFilingSuggestions, useFitsNone } from '../filingSuggestions'
import Menu from '../components/Menu'
import type { MenuItem } from '../components/Menu'
import TokenPrompt from '../components/TokenPrompt'
import { ageSince, announceChange, isOpenItem, nowSeconds, UNFILED_WINDOW } from '../format'
import { useProjects, useRoute, withProject } from '../project'
import { useApi } from '../useApi'
import type { BoardResponse, Card, Decision, ItemSuggestion, Project, UnfiledRow } from '../types'

// One write per row, always to POST /api/items/{id}/filing.
type Body = Record<string, string>

const OPEN_COLUMNS = ['todo', 'in_progress', 'review']
const ALL = '*'
const DECISION_PAGE = 20
const DECISION_MAX = 200 // the API's page cap

interface DecisionPage { decisions: Decision[]; total: number }

// Unsorted decisions, newest first, a page at a time. Filing re-reads the same window (one row shorter)
// so an offset never skips a row. Never part of the item list, the badge or the Unfiled count.
function useUnsortedDecisions(onAuth: () => void) {
  const [rows, setRows] = useState<Decision[]>([])
  const [total, setTotal] = useState(0)
  const seq = useRef(0)
  const read = useCallback(async (limit: number, offset: number): Promise<DecisionPage | null> => {
    const n = ++seq.current
    try {
      const page = await apiGet<DecisionPage>(`/api/decisions?unsorted=1&limit=${limit}${offset ? `&offset=${offset}` : ''}`)
      if (n !== seq.current || !Array.isArray(page?.decisions)) return null
      return { decisions: page.decisions, total: Number(page.total) || 0 }
    } catch (e) {
      if (e instanceof AuthError) onAuth()
      return null
    }
  }, [onAuth])
  const reload = useCallback(
    () => read(DECISION_PAGE, 0).then((p) => { if (p) { setRows(p.decisions); setTotal(p.total) } }),
    [read])
  useEffect(() => { void reload() }, [reload])
  const more = async () => {
    const p = await read(DECISION_PAGE, rows.length)
    if (!p) return
    setRows((cur) => {
      const have = new Set(cur.map((d) => d.reply_code))
      return [...cur, ...p.decisions.filter((d) => !have.has(d.reply_code))]
    })
    setTotal(p.total)
  }
  const filed = async (code: string) => {
    const span = Math.min(DECISION_MAX, Math.max(DECISION_PAGE, rows.length - 1))
    setRows((cur) => cur.filter((d) => d.reply_code !== code))
    setTotal((t) => Math.max(0, t - 1))
    const p = await read(span, 0)
    if (p) { setRows(p.decisions); setTotal(p.total) }
  }
  return { rows, total, more, filed, reload }
}

// Open epics (not Backlog) per project key; ALL is every project, for rows with no project.
function useOpenEpics(keys: string[]): Record<string, Card[]> {
  const [byProject, setByProject] = useState<Record<string, Card[]>>({})
  const wanted = [...new Set(keys)].sort().join(',')
  useEffect(() => {
    let live = true
    const list = wanted ? wanted.split(',') : []
    void Promise.all(list.map((k) =>
      apiGet<BoardResponse>(k === ALL ? '/api/board' : `/api/board?project=${encodeURIComponent(k)}`)
        .then((b) => [k, (Array.isArray(b?.columns) ? b.columns : [])
          .filter((c) => OPEN_COLUMNS.includes(c.column)).flatMap((c) => c.cards ?? [])] as const)
        .catch(() => [k, []] as const),
    )).then((pairs) => { if (live) setByProject(Object.fromEntries(pairs)) })
    return () => { live = false }
  }, [wanted])
  return byProject
}

interface ActionsProps {
  rows: UnfiledRow[]
  epics: Record<string, Card[]>
  projects: Project[] | null
  busy: boolean
  run: (rows: UnfiledRow[], body: (r: UnfiledRow) => Body) => void
  second?: boolean // a suggestion stands above it and has the main button
}

// File to epic ▾ · Standalone task · Ignore, for one row or for the bulk selection.
function Actions({ rows, epics, projects, busy, run, second }: ActionsProps) {
  const keys = new Set(rows.map((r) => r.project_key ?? ALL))
  const scope = keys.size === 1 ? [...keys][0] : ALL
  const name = (key: string) => projects?.find((p) => p.key === key)?.name ?? key
  const epicItems: MenuItem[] = (epics[scope] ?? []).map((e) => ({
    label: `${e.key} · ${e.title}`,
    group: name(e.project_key),
    onSelect: () => run(rows, () => ({ filing: 'epic', epic_key: e.key })),
  }))
  const homeless = rows.some((r) => !r.project_key)
  return (
    <div className="btns">
      <Menu label="File to epic ▾" className={second ? 'btn g' : undefined} disabled={busy} items={epicItems} empty="No open epics." />
      {homeless ? (
        <Menu label="Standalone task" className="btn g" disabled={busy || !projects?.length}
          items={(projects ?? []).map((p) => ({
            label: p.name,
            group: 'Choose a project',
            onSelect: () => run(rows, (r): Body => (r.project_key ? { filing: 'standalone' } : { filing: 'standalone', project_key: p.key })),
          }))} />
      ) : (
        <button type="button" className="btn g" disabled={busy}
          onClick={() => run(rows, () => ({ filing: 'standalone' }))}>
          Standalone task
        </button>
      )}
      <button type="button" className="btn g" disabled={busy}
        onClick={() => run(rows, () => ({ filing: 'ignored' }))}>
        Ignore
      </button>
    </div>
  )
}

export default function Unfiled({ embedded = false }: { embedded?: boolean }) {
  const { project } = useRoute()
  const projects = useProjects()
  const { data, setData, needsAuth, setNeedsAuth, error, setError, load } =
    useApi<UnfiledRow[]>(withProject('/api/unfiled', project), 'Could not load.')
  const [showOlder, setShowOlder] = useState(false)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [progress, setProgress] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const onAuth = useCallback(() => setNeedsAuth(true), [setNeedsAuth])
  const decisions = useUnsortedDecisions(onAuth)
  const decisionTotal = decisions.total
  const sugg = useFilingSuggestions(withProject('/api/filing-suggestions', project), onAuth)
  const act = useAct(onAuth, setError)
  const fitsNone = useFitsNone(onAuth, setError)
  const byItem = useMemo(() => {
    const m = new Map<number, ItemSuggestion[]>()
    for (const s of [...sugg.data.items].sort((a, b) => a.rank - b.rank)) m.set(s.item_id, [...(m.get(s.item_id) ?? []), s])
    return m
  }, [sugg.data.items])
  const dropItem = (id: number) => setData((d) => (Array.isArray(d) ? d.filter((r) => r.id !== id) : d))
  const dropSuggestions = (ids: number[]) => sugg.setData((d) => ({
    ...d, items: d.items.filter((s) => !ids.includes(s.id)), tasks: d.tasks.filter((s) => !ids.includes(s.id)),
    questions: d.questions.filter((s) => !ids.includes(s.id)),
  }))

  const all = useMemo(() => (Array.isArray(data) ? data : []), [data])
  // Open items only, newest first; the API's own order is oldest first.
  const open = useMemo(() => all.filter(isOpenItem)
    .sort((a, b) => b.last_activity_at - a.last_activity_at || b.id - a.id), [all])
  const cutoff = nowSeconds() - UNFILED_WINDOW
  const recent = open.filter((r) => r.last_activity_at >= cutoff)
  const olderCount = open.length - recent.length
  const shown = showOlder ? open : recent
  const picked = shown.filter((r) => selected.has(r.id))
  const epics = useOpenEpics(shown.map((r) => r.project_key ?? ALL))

  // Sequential, so the count is honest; the first failure stops the run and is shown.
  const run = async (rows: UnfiledRow[], body: (r: UnfiledRow) => Body) => {
    setBusy(true)
    setError(null)
    const filed: number[] = []
    const many = rows.length > 1
    if (many) setProgress(`Filed 0/${rows.length}`)
    try {
      for (const r of rows) {
        try {
          await apiPost(`/api/items/${r.id}/filing`, body(r))
        } catch (e) {
          if (e instanceof AuthError) setNeedsAuth(true)
          else setError(`Filing "${r.title}" failed; stopped after ${filed.length} of ${rows.length}.`)
          return
        }
        filed.push(r.id)
        if (many) setProgress(`Filed ${filed.length}/${rows.length}`)
      }
    } finally {
      const gone = new Set(filed)
      setData((d) => (Array.isArray(d) ? d.filter((r) => !gone.has(r.id)) : d))
      setSelected((s) => new Set([...s].filter((id) => !gone.has(id))))
      setBusy(false)
      if (filed.length) announceChange()
    }
  }

  if (needsAuth) return <TokenPrompt onSaved={() => { void load(); void decisions.reload() }} />

  const toggle = (id: number) =>
    setSelected((s) => {
      const n = new Set(s)
      if (n.has(id)) n.delete(id)
      else n.add(id)
      return n
    })
  const allPicked = shown.length > 0 && picked.length === shown.length
  const actionProps = { epics, projects, busy, run: (rows: UnfiledRow[], body: (r: UnfiledRow) => Body) => void run(rows, body) }
  const Wrap = embedded ? 'div' : 'main'
  const olderButton = (label: string, inline = false) => (
    <button type="button" className={inline ? 'more' : `chip${showOlder ? ' on' : ''}`} aria-pressed={inline ? undefined : showOlder}
      onClick={() => setShowOlder(!showOlder)}>
      {label}
    </button>
  )

  return (
    <Wrap className="screen list">
      <div className="top">
        {!embedded && <h1 className="t">Unfiled</h1>}
        <p className="s">{`Not filed yet · ${recent.length} open from the last 14 days`}</p>
      </div>
      {olderCount > 0 && (recent.length > 0 || showOlder) && (
        <div className="filters">{olderButton(showOlder ? 'Hide older' : `Show older (${olderCount})`)}</div>
      )}
      <div className="body">
        {error && <p className="error" role="alert">{error}</p>}
        {progress && <p className="progress" role="status">{progress}</p>}
        {shown.length > 0 && (
          <div className="bulk">
            <label className="check">
              <input type="checkbox" checked={allPicked}
                onChange={() => setSelected(allPicked ? new Set() : new Set(shown.map((r) => r.id)))} />
              <span>Select all shown</span>
            </label>
            {picked.length > 0 && (
              <div className="bulk-actions" role="toolbar" aria-label="Bulk actions">
                <span className="meta">{`${picked.length} selected`}</span>
                <Actions rows={picked} {...actionProps} />
              </div>
            )}
          </div>
        )}
        {data != null && open.length === 0 && sugg.data.questions.length === 0 && sugg.data.tasks.length === 0 && <p className="s none">{decisionTotal > 0 ? 'No unfiled items.' : 'Nothing to file.'}</p>}
        {data != null && open.length > 0 && shown.length === 0 && (
          <p className="s none">
            Nothing to file in the last 14 days. {olderButton(`Show older (${olderCount})`, true)}.
          </p>
        )}
        <ul className="rows">
          {shown.map((r) => (
            <li key={r.id} className="card urow">
              <div className="h">
                <input type="checkbox" aria-label={`Select ${r.title}`} checked={selected.has(r.id)} onChange={() => toggle(r.id)} />
                <span className="ti">{r.title}</span>
                {r.url && <a className="ext" href={r.url} target="_blank" rel="noreferrer">open ↗</a>}
              </div>
              <div className="meta">
                <span className="src">{r.source}</span>
                {` ${r.external_id} · ${r.category.replaceAll('_', ' ')} · ${ageSince(r.last_activity_at) ?? ''}`}
                {r.project_key && <span className="proj">{r.project_key}</span>}
                {' '}<FormatChip missing={r.format_missing} />
              </div>
              <ItemSuggestionLine rows={byItem.get(r.id) ?? []} busy={busy} act={act}
                onFiled={() => dropItem(r.id)} onDismissed={(id) => dropSuggestions([id])} />
              <Actions rows={[r]} {...actionProps} second={byItem.has(r.id)} />
            </li>
          ))}
        </ul>
        <EpicProposals rows={sugg.data.proposals} busy={busy} act={act}
          onGone={(id, made) => (made ? void sugg.load()
            : sugg.setData((d) => ({ ...d, proposals: d.proposals.filter((p) => p.id !== id) })))} />
        <TaskSuggestions rows={sugg.data.tasks} busy={busy} act={act} fitsNone={fitsNone} onGone={dropSuggestions} />
        <QuestionSuggestions rows={sugg.data.questions} busy={busy} act={act} onGone={dropSuggestions} />
        {[false, true].map((hand) => (
          <AutoFilings key={String(hand)} rows={sugg.data.auto.filter((a) => !!a.by_hand === hand)} title={hand ? 'Merged or moved by hand' : undefined}
            busy={busy} act={act} onGone={(id) => sugg.setData((d) => ({ ...d, auto: d.auto.filter((a) => a.id !== id) }))} />
        ))}
        {decisionTotal > 0 && (
          <section className="decisions-group" aria-label="Decisions to file">
            <h2>{`Decisions to file · ${decisionTotal}`}</h2>
            <ul className="rows">
              {decisions.rows.map((d) => (
                <DecisionFile key={d.reply_code} decision={d} projects={projects} onAuth={onAuth}
                  onFiled={(code) => void decisions.filed(code)} />
              ))}
            </ul>
            {decisions.rows.length < decisionTotal && (
              <button type="button" className="more" onClick={() => void decisions.more()}>
                {`Show ${Math.min(DECISION_PAGE, decisionTotal - decisions.rows.length)} more`}
              </button>
            )}
          </section>
        )}
      </div>
    </Wrap>
  )
}
