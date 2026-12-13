// A value naming one of a decision's options: the agent's pick or an answer. It names an option by its exact
// text, or by its letter ("b" is the second option, the way the server counts). Exact text wins, so an option
// that is itself a letter keeps its place. Returns that option's place, or null when the value is empty or
// names none of the options (an Other answer in his own words).
export function optionIndex(options: readonly string[], value: string | null | undefined): number | null {
  const v = (value ?? '').trim()
  if (!v) return null
  const exact = options.indexOf(v)
  if (exact >= 0) return exact
  if (/^[a-z]$/i.test(v)) {
    const i = v.toLowerCase().charCodeAt(0) - 97
    return i < options.length ? i : null
  }
  return null
}
