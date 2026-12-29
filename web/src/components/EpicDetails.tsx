import { useState } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'
import { waitKind, who } from '../format'
import type { EpicDetailResponse } from '../types'
import { ChangeTypeSelect, ChangeTypeTag, FormatGaps } from './ChangeType'
import Panel from './Panel'
import Prop from './Prop'

type Epic = EpicDetailResponse['epic']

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

// The epic's details as a panel on the page (loopboard#55; it was the `…` sheet of the top bar until then), the task
// page's Details style: its key facts, then "All details" opening the rest in place. The key facts leave out what the
// page already shows on its first screen: the stage (the brief's header) and the progress (the brief's bar and the
// Tasks heading), so the progress row is gone and the seven-stage track sits under All details only.
export default function EpicDetails({ epic, relations, badge, onAuth, onChanged }: {
  epic: Epic
  relations: string[] // "X blocks Y" lines
  badge: string
  onAuth: () => void
  onChanged: () => Promise<void>
}) {
  const [all, setAll] = useState(false)
  const kind = waitKind(epic.waiting_on)
  const waiting = epic.waiting_on ? <span className={kind ? `wait-${kind}` : undefined}>{who(epic.waiting_on)}</span> : '—'
  const owner = epic.owner || '—'
  const toggle = (
    <button type="button" className="panel-more td-all" aria-expanded={all} onClick={() => setAll(!all)}>
      {all ? <ChevronUp aria-hidden="true" /> : <ChevronDown aria-hidden="true" />}
      {all ? 'Fewer details' : 'All details: stage, change type, format, links'}
    </button>
  )
  return (
    <Panel title="Details" aside={<ChangeTypeTag v={epic} />} className="td-details ep-details">
      {all ? (
        <dl className="props panel-body">
          <Prop name="Stage"><StageTrack stage={epic.stage} column={epic.column} /></Prop>
          <Prop name="Change type">
            <ChangeTypeSelect path={`/api/epics/${encodeURIComponent(epic.key)}`} v={epic} onAuth={onAuth} onChanged={onChanged} />
          </Prop>
          {epic.column !== 'done' && epic.column !== 'canceled' && (
            <Prop name="Format"><FormatGaps missing={epic.format_missing} notes={epic.format_notes} v={epic} /></Prop>
          )}
          {epic.collection && <Prop name="Kind of epic">A collection of small fixes: no design or plan needed</Prop>}
          <Prop name="Owner">{owner}</Prop>
          <Prop name="Waiting on">{waiting}</Prop>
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
      ) : (
        <dl className="props panel-body td-facts">
          <Prop name="Waiting on">{waiting}</Prop>
          <Prop name="Owner">{owner}</Prop>
        </dl>
      )}
      {toggle}
    </Panel>
  )
}
