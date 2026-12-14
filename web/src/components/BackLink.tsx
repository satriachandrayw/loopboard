import type { MouseEvent } from 'react'
import { ArrowLeft } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cameFrom, goUp, screenName } from '../back'

// The Back control at the top of a detail page: back to the screen it was opened from, else up to `parent`.
// It is a real link, so a modified or middle click opens the target in a new tab as usual.
// `compact`: the arrow only, its words kept for screen readers (the task page's top bar).
export default function BackLink({ parent, compact = false }: { parent: string | null; compact?: boolean }) {
  const from = cameFrom()
  const to = from ?? parent
  if (to === null) return null
  const href = to || '#/board'
  const onClick = (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    if (from !== null) history.back()
    else goUp(href)
  }
  return (
    <nav aria-label="Back" className="td-back">
      <Button asChild variant="ghost" size="sm" className="h-10 -ml-2 text-muted-foreground md:h-8">
        <a href={href} onClick={onClick}><ArrowLeft aria-hidden="true" />
          {compact ? <span className="sr-only">{`Back to ${screenName(href)}`}</span> : `Back to ${screenName(href)}`}</a>
      </Button>
    </nav>
  )
}
