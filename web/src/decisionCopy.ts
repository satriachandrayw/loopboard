// Every string the decision UI shows (read-only phase).
export const DECISIONS_HEADING = 'Decisions'
export const DECISION_OPEN_ONE = '1 decision open'
export const DECISION_OPEN_MANY = '{n} decisions open'

export const DECISION_PICK_LABEL = 'picked'
export const DECISION_VIA_LABEL = 'via'
export const DECISION_TARGET_LABEL = 'target'
export const DECISION_EVIDENCE_LABEL = 'outcome'

export const DECISION_STATUS_TEXT: Record<string, string> = {
  open: 'open', answered: 'answered', done: 'done', failed: 'failed', moot: 'moot',
  expired: 'expired', dropped: 'dropped',
}
