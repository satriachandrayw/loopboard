// Lifecycle evidence copy (pinned; the worker's evidence.LABELS says the same, docs/api.md).
export const EVIDENCE_LABELS: Record<string, string> = {
  tracker: 'No tracker issue linked',
  design_or_plan: 'No design or plan note linked',
  agent: 'No agent linked to the running work',
  pr: 'No pull request linked',
  artifact: 'No artifact linked',
  pr_or_artifact: 'No pull request or artifact linked',
  owner_work: 'Done by the owner: no agent needed',
  no_repo: 'This project has no repo: no tracker issue needed',
  before_rules: 'Created before the evidence rules',
  no_epic: 'Fits no epic: no design or plan needed',
  collection: 'Its epic is a collection of small fixes: no design or plan needed',
  tracker_blocked: 'Its tracker issue is blocked: no agent needed',
}

// What each rule asks for, shown beside what satisfies it.
export const EVIDENCE_RULE_NAME: Record<string, string> = {
  tracker: 'Tracker issue',
  design_or_plan: 'Design or plan',
  agent: 'Agent',
  pr: 'Pull request',
  artifact: 'Artifact',
  pr_or_artifact: 'Pull request or artifact',
}

// Rule order everywhere; `pr_or_artifact` sits in the `pr` slot.
export const EVIDENCE_RULES = ['tracker', 'design_or_plan', 'agent', 'pr', 'pr_or_artifact', 'artifact']

export const EVIDENCE_STAGES: [string, string][] = [
  ['backlog', 'Backlog'], ['ready', 'Ready'], ['in_progress', 'In progress'], ['review', 'Review'],
]

// How long a row has sat in its stage reads `<age> <phrase>`: `3d in backlog`, `3d ready`, `3d in progress`.
export const EVIDENCE_STAGE_PHRASE: Record<string, string> = {
  backlog: 'in backlog', ready: 'ready', in_progress: 'in progress', review: 'in review',
}

export const EVIDENCE_EMPTY = 'Every open task has its evidence.'

export const evidenceLabel = (code: string) => EVIDENCE_LABELS[code] ?? code.replaceAll('_', ' ')
