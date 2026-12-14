// The roles and kinds PUT /api/doc-links takes (docs/api.md, Doc links), with their display names.
export const DOC_ROLES: [string, string][] = [
  ['design', 'Design'], ['plan', 'Plan'], ['artifact', 'Artifact'], ['adr', 'ADR'], ['research', 'Research'], ['other', 'Other'],
]
export const DOC_ROLE_NAME: Record<string, string> = Object.fromEntries(DOC_ROLES)
