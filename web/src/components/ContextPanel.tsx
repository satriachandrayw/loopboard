import { BookOpen } from 'lucide-react'
import { obsidianHref, useNoteConfig, type NoteConfig } from '../noteLinks'
import { asContext, hubName, topicLabel } from '../projectContext'
import { shortDate } from '../status'
import { useApi } from '../useApi'

// A wiki note's name: an Obsidian deep link when a vault is set and the note has a page (the same link an epic's
// note doc link builds), else plain text.
function NoteName({ path, label, cfg, className }: { path: string | null; label: string; cfg: NoteConfig | null;
  className: string }) {
  const href = path ? obsidianHref(path, cfg) : null
  return href
    ? <a className={className} href={href} title={`Open ${path} in Obsidian`}>{label}</a>
    : <span className={className} title={path ?? undefined}>{label}</span>
}

// The project page's Context panel (issue #42): the project's wiki hub summary and its topics, one line each, read-
// only (the wiki is the one place to edit them), with a link to the hub and the last sync's date. A project whose
// hub lists no topics, or that has no hub, reads "No context yet". Nothing renders until the read answers, and an
// older Worker without the read shows no panel.
export default function ContextPanel({ project }: { project: string }) {
  const cfg = useNoteConfig()
  const { data } = useApi<unknown>(`/api/projects/${encodeURIComponent(project)}/context`, '')
  const r = asContext(data)
  if (!r) return null
  const ctx = r.context
  const topics = ctx?.topics ?? []
  return (
    <section className="sp-sec" aria-label="Context">
      <h2 className="sp-lbl">Context</h2>
      <div className="sp-panel sp-ctx">
        {topics.length ? (
          <>
            {ctx?.summary && <p className="sp-ctx-sum">{ctx.summary}</p>}
            <ul className="sp-ctx-topics" aria-label="Topics">
              {topics.map((t) => (
                <li key={t.name}>
                  <NoteName className="sp-ctx-name" path={t.path} label={topicLabel(t.name, ctx?.hub ?? null)} cfg={cfg} />
                  {t.line && <span className="sp-ctx-line">{t.line}</span>}
                </li>
              ))}
            </ul>
          </>
        ) : <p className="sp-empty">No context yet</p>}
        {ctx && (
          <p className="sp-ctx-foot">
            {ctx.hub && (
              <>
                <BookOpen className="sp-ctx-icon" aria-hidden="true" />
                <NoteName className="sp-ctx-hub" path={ctx.hub} label={`${hubName(ctx.hub)} hub`} cfg={cfg} />
                <span aria-hidden="true">·</span>
              </>
            )}
            <span>{`Synced ${shortDate(ctx.synced_at)}`}</span>
          </p>
        )}
      </div>
    </section>
  )
}
