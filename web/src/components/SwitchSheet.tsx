import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Copy, TriangleAlert, X } from 'lucide-react'
import { STATUS_TEXT, taskHref } from '../format'
import { cap, clock, forAgent, forWhom, low, plainDay, problems, readText, whenText } from '../switches'
import type { NotLivePull, SwitchDate, SwitchRow } from '../types'
import { useCopy } from '../useCopy'

export const Ring = () => <span className="sp-ring" aria-hidden="true" />

export function CopyButton({ text, children }: { text: string; children: string }) {
  const [state, copy] = useCopy()
  return (
    <button type="button" className="sw-btn" onClick={() => void copy(text)}>
      <Copy aria-hidden="true" /><span aria-live="polite">{state === 'copied' ? 'Copied' : state === 'failed' ? 'Copy failed' : children}</span>
    </button>
  )
}

function stateText(r: SwitchRow): string {
  if (r.group === 'testing') return `In a test: ${r.test ? low(forWhom(r.test)) : 'some visitors'} get it`
  if (r.group === 'starts') return 'Ready. It starts by itself.'
  if (r.group === 'stopped') return 'Stopped for now'
  if (r.group === 'cleanup') return 'Left over'
  return r.on_hold ? 'Switched off, on hold' : 'Switched off: visitors don’t see it'
}

function settingText(r: SwitchRow): string {
  if (r.group === 'stopped') return 'On in the live settings. Here “on” means stopped.'
  if (r.group === 'starts') return 'On in the live settings already; the date decides.'
  return `${r.on ? 'On' : 'Off'} in the live settings.`
}

const Fact = ({ name, sub, children }: { name: string; sub?: ReactNode; children: ReactNode }) => (
  <div><dt>{name}</dt><dd>{children}{sub && <span className="sp-sub">{sub}</span>}</dd></div>
)
const Miss = () => <span className="sp-mute">Not written down</span>

function Facts({ r, pull, now }: { r: SwitchRow; pull: NotLivePull | undefined; now: number }) {
  const when = (m: SwitchDate) => <b>{cap(whenText(m, now))}</b>
  const day = (m: SwitchDate | null) => (m ? [plainDay(m, now), clock(m)].filter(Boolean).join(', ') : <Miss />)
  const waits = r.group === 'off' || r.group === 'stopped'
  const t = r.task
  return (
    <dl className="sw-facts">
      {r.cleanup && <Fact name="Decided">{r.cleanup}</Fact>}
      {(waits || r.waits_for) && <Fact name={r.on_hold ? 'Why' : 'Waits for'}>{r.waits_for ? cap(r.waits_for) : <Miss />}</Fact>}
      {r.group === 'testing' && r.test && (
        <>
          <Fact name="For whom">{forWhom(r.test)}</Fact>
          <Fact name="Running since">{day(r.test.start)}</Fact>
          <Fact name="Result">{r.test.result ? when(r.test.result) : <Miss />}</Fact>
        </>
      )}
      {r.group === 'starts' && r.due_is === 'starts' && r.due && <Fact name="Starts">{when(r.due)}</Fact>}
      {(waits || r.next || r.next_is) && <Fact name="Next" sub={r.next ? r.next_is : undefined}>{r.next ? when(r.next) : r.next_is ?? (r.on_hold ? 'Nothing planned' : <Miss />)}</Fact>}
      {waits && <Fact name={r.group === 'off' ? 'Built' : 'Stopped since'}>{day(r.since)}</Fact>}
      {r.group === 'cleanup' && <Fact name="Ended">{day(r.ended)}</Fact>}
      {r.pull && (
        <Fact name="Removed in" sub={pull && (pull.state === 'merged' ? 'Merged, waits for a release' : 'Still open')}>
          {pull?.url ? <a href={pull.url} target="_blank" rel="noopener noreferrer">{`#${r.pull}`}</a> : `#${r.pull}`}
        </Fact>
      )}
      <Fact name="Task" sub={t?.title && [t.key, t.status && (STATUS_TEXT[t.status] ?? t.status)].filter(Boolean).join(' · ')}>
        {!t ? <span className="sp-mute">None linked</span> : t.title ? <a href={taskHref(t.key)}>{t.title}</a> : <>{t.key}<span className="sp-sub">Not on this board</span></>}
      </Fact>
    </dl>
  )
}

// The details of one switch (loopboard#136): from the side on a wide screen, from below on a phone. It stays in the page while
// closed, so opening and closing are transitions that can turn round at any moment; the page behind is free at once.
export default function SwitchSheet({ row, pull, now, onClose }: { row: SwitchRow | null; pull: NotLivePull | undefined; now: number; onClose: () => void }) {
  const [last, setLast] = useState({ row, pull })
  if (row && (row !== last.row || pull !== last.pull)) setLast({ row, pull })
  const r = row ?? last.row
  const open = row !== null
  const sheet = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const from = document.activeElement as HTMLElement | null
    const root = document.getElementById('root')
    if (root) root.inert = true
    sheet.current?.focus({ preventScroll: true })
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('keydown', esc)
      if (root) root.inert = false
      from?.focus({ preventScroll: true })
    }
  }, [open, onClose])
  return createPortal(
    <div className={`sw-over${open ? ' sw-open' : ''}`}>
      <div className="sw-back" aria-hidden="true" onClick={onClose} />
      <div ref={sheet} className="sw-sheet" role="dialog" aria-modal="true" aria-labelledby="sw-title" aria-hidden={!open} tabIndex={-1}>
        {r && (
          <>
            <div className="sw-sh">
              <h2 id="sw-title">{r.name}</h2>
              <button type="button" className="sw-x" aria-label="Close" onClick={onClose}><X aria-hidden="true" /></button>
            </div>
            <div className="sw-body" key={r.id}>
              <p className="sw-state">{stateText(r)}</p>
              {problems(r, now).map((p) => <p key={p} className="sw-state sw-red"><Ring />{p}</p>)}
              <p className="sw-what">{r.what}</p>
              {r.careful && <div className="sw-care"><TriangleAlert aria-hidden="true" /><span>{r.careful}</span></div>}
              <Facts r={r} pull={last.pull} now={now} />
              {r.kept_at && <p className="sw-foot">{`Its entry in the list can’t be read now. These words are from ${readText(r.kept_at, now)}.`}</p>}
              <div className="sw-agent">
                <h3 className="sp-lbl">For an agent</h3>
                <code className="sw-code">{r.key}</code>
                <p>{settingText(r)}</p>
                <CopyButton text={forAgent(r)}>Copy for an agent</CopyButton>
              </div>
            </div>
          </>
        )}
      </div>
    </div>, document.body)
}
