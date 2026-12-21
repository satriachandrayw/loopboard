import { describe, expect, it } from 'vitest'
import { actorName, describeActivity, personName } from './activity'
import type { ActivityRow, Decision } from './types'

const ev = (kind: string, payload: Record<string, unknown> | null, extra: Record<string, unknown> = {}): ActivityRow => ({
  type: 'event', id: 1, at: 100, actor: 'hermes', via: 'api', kind, payload, ...extra,
} as ActivityRow)

describe('plain names', () => {
  it('test_people_and_agents_get_plain_names', () => {
    expect(personName('human:owner')).toBe('you')
    expect(personName('agent:hermes')).toBe('Hermes')
    expect(personName('source:github')).toBe('GitHub')
    expect(personName(null)).toBe('nobody')
  })

  it('test_actors_get_plain_names', () => {
    expect(actorName('owner@example.com')).toBe('you')
    expect(actorName('hermes')).toBe('Hermes')
    expect(actorName('github-sync-1794502819')).toBe('GitHub sync')
    expect(actorName('hermes-asks-sync-1795334822')).toBe('Hermes asks sync')
    expect(actorName('github-issues-sync-1797090352')).toBe('GitHub issues sync')
    expect(actorName('cron')).toBe('Loopboard')
    expect(actorName('work-type')).toBe('Loopboard (work type)')
    expect(actorName('auto-file')).toBe('Loopboard (auto-filing)')
    expect(actorName('agent:coder')).toBe('Coder')
  })
})

describe('field changes', () => {
  it('test_status_change_says_from_and_to', () => {
    const a = describeActivity(ev('task.status_changed', { from: 'todo', to: 'in_progress' }))
    expect(a.changes).toEqual(['Status: todo → in progress'])
    expect(a.by).toBe('Hermes')
  })

  it('test_status_change_by_a_decision_says_why', () => {
    const a = describeActivity(ev('task.status_changed', { from: 'review', to: 'done', reason: 'Decision D-12 answered' }))
    expect(a.changes).toEqual(['Status: review → done (Decision D-12 answered)'])
  })

  it('test_update_lists_each_field_from_and_to', () => {
    const a = describeActivity(ev('task.updated', {
      waiting_on: { from: 'human:owner', to: 'agent:hermes' },
      epic_key: { from: 'DEMO-E1', to: 'DEMO-E2' },
      priority: { from: 'medium', to: 'high' },
      labels: { from: [], to: ['api', 'ui'] },
      change_type_source: { from: 'ai', to: 'manual' },
    }))
    expect(a.changes).toEqual([
      'Waiting on: you → Hermes', 'Epic: DEMO-E1 → DEMO-E2', 'Priority: medium → high', 'Labels: none → api, ui',
    ])
  })

  it('test_epic_cleared_says_no_epic', () => {
    expect(describeActivity(ev('task.updated', { epic_key: { from: 'DEMO-E2', to: null } })).changes)
      .toEqual(['Epic: DEMO-E2 → no epic'])
  })

  it('test_old_rows_without_the_old_value_say_changed', () => {
    const a = describeActivity(ev('task.updated', { waiting_on: 'agent:hermes', priority: 'high', epic_key: 'DEMO-E3' }))
    expect(a.changes).toEqual(['Waiting on: changed to Hermes', 'Priority: changed to high', 'Epic: changed to DEMO-E3'])
  })

  it('test_long_text_fields_show_their_new_text', () => {
    const a = describeActivity(ev('task.updated', { description: { from: 'Old words.', to: 'New words.' } }))
    expect(a.changes).toEqual(['Description: changed'])
    // one text right under its own change line needs no label again
    expect(a.texts).toEqual([{ body: 'New words.' }])
  })

  it('test_two_long_texts_keep_their_labels', () => {
    const a = describeActivity(ev('task.updated', { goal: { from: 'A', to: 'B' }, description: { from: 'C', to: 'D' } }))
    expect(a.texts).toEqual([{ label: 'Goal', body: 'B' }, { label: 'Description', body: 'D' }])
  })

  it('test_done_when_is_called_done_when', () => {
    const a = describeActivity(ev('task.updated', { done_when: { from: 'A', to: '- B' } }))
    expect(a.changes).toEqual(['Done when: changed'])
  })

  it('test_a_rewrite_that_stops_following_the_source_says_so', () => {
    const a = describeActivity(ev('task.updated', { text_from_source: { from: 1, to: 0 }, via_script: 'rewrite_text' }))
    expect(a.changes).toEqual(['Text: no longer follows its source'])
  })

  it('test_unchanged_fields_are_left_out', () => {
    const a = describeActivity(ev('task.updated', { goal: { from: 'Same', to: 'Same' }, owner: { from: 'a', to: 'b' } }))
    expect(a.changes).toEqual(['Owner: a → b'])
  })

  it('test_auto_filing_and_moves_say_why', () => {
    expect(describeActivity(ev('task.updated', { epic_key: { from: null, to: 'DEMO-E4' }, auto: true, score: 0.9 }))
      .changes).toEqual(['Epic: no epic → DEMO-E4 (filed automatically)'])
    expect(describeActivity(ev('task.updated', { epic_key: 'DEMO-E1', why: 'its epic moved to CHECK' })).changes)
      .toEqual(['Epic: changed to DEMO-E1 (its epic moved to CHECK)'])
  })

  it('test_a_question_task_in_its_cards_project_says_why', () => {
    expect(describeActivity(ev('task.created', { project_key: 'OPS', why: 'its decision D-1 names OPS-1' })).changes)
      .toEqual(['In OPS (its decision D-1 names OPS-1)'])
    const moved = { from: 'DEMO-2', to: 'OPS-3', to_project: 'OPS', why: 'its decision D-1 names OPS-1', follows: 'D-1' }
    expect(describeActivity(ev('task.moved', moved)).changes)
      .toEqual(['Key: DEMO-2 → OPS-3 (moved to project OPS: its decision D-1 names OPS-1)'])
    expect(describeActivity(ev('task.moved', { from: 'DEMO-2', to: 'OPS-3', to_project: 'OPS' })).changes)
      .toEqual(['Key: DEMO-2 → OPS-3 (moved to project OPS)'])
  })

  it('test_a_mirror_task_following_its_decision_says_which_card', () => {
    const p = { epic_key: { from: null, to: 'DEMO-E1' }, why: 'its decision D-1 names DEMO-1', follows: 'D-1' }
    expect(describeActivity(ev('task.updated', p)).changes)
      .toEqual(['Epic: no epic → DEMO-E1 (its decision D-1 names DEMO-1)'])
  })
})

describe('links and items', () => {
  const item = { source: 'github', title: 'fix: retry uploads', url: 'https://github.com/o/r/pull/5', external_id: 'o/r#5' }

  it('test_new_link_names_the_item_title_and_source', () => {
    const a = describeActivity(ev('item.linked', { task_key: 'DEMO-1' }, { subject_type: 'item', item }))
    expect(a.what).toBe('Linked GitHub PR o/r#5: fix: retry uploads')
    expect(a.href).toBe('https://github.com/o/r/pull/5')
  })

  it('test_item_change_says_what_changed', () => {
    const a = describeActivity(ev('item.updated', { status_category: { from: 'review', to: 'done' }, merged_at: { from: null, to: 0 } },
      { subject_type: 'item', item: { ...item, source: 'kanban', external_id: 't_1', url: null } }))
    expect(a.what).toBe('Kanban card t_1: fix: retry uploads')
    expect(a.changes).toEqual(['Status: review → done', 'Merged: none → 1 Jan 1970, 07:00 WIB'])
  })

  it('test_a_link_without_its_item_still_reads', () => {
    expect(describeActivity(ev('item.linked', { task_key: 'DEMO-1' })).what).toBe('Linked work')
  })
})

describe('messages and decisions', () => {
  it('test_runner_message_shows_its_text', () => {
    const a = describeActivity(ev('task.message_queued', { kind: 'send_back', runner: 'hermes', message: 3 },
      { actor: 'owner@example.com', message: { kind: 'send_back', text: 'Tests miss the empty case.' } }))
    expect(a.what).toBe('Sent back (Hermes)')
    expect(a.texts).toEqual([{ body: 'Tests miss the empty case.' }])
    expect(a.by).toBe('you')
  })

  it('test_agent_reply_shows_the_reply', () => {
    const a = describeActivity(ev('task.message_acted', { message: 3, evidence: 'PR #9', reply: 'Fixed in #9.' }))
    expect(a.what).toBe('Agent replied')
    expect(a.texts).toEqual([{ body: 'Fixed in #9.' }])
  })

  it('test_decision_answer_shows_question_answer_and_who', () => {
    const d = {
      type: 'decision', at: 100, id: 4, reply_code: 'D-12', question: 'Ship on Friday?', status: 'answered',
      answer: 'Yes, ship it.', answered_by: 'owner@example.com', task_key: 'DEMO-1',
    } as unknown as ActivityRow & Decision
    const a = describeActivity(d)
    expect(a.what).toBe('Decision D-12 answered')
    expect(a.texts).toEqual([{ label: 'Question', body: 'Ship on Friday?' }, { label: 'Answer', body: 'Yes, ship it.' }])
    expect(a.by).toBe('you')
  })
})
