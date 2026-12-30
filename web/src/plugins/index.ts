// The plugins of this build (docs/plugins.md): one entry each. One shows only while the server says it is on (on.ts).
// A page is loaded apart, when it is opened, so the rest of the app never runs its code.
import { lazy } from 'react'
import type { ComponentType, LazyExoticComponent } from 'react'
import { Boxes } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

export interface Plugin { id: string; name: string; icon: LucideIcon; page: LazyExoticComponent<ComponentType> }

export const PLUGINS: Plugin[] = [
  { id: 'sandboxes', name: 'Sandboxes', icon: Boxes, page: lazy(() => import('./sandboxes/Page')) },
]

export const pluginById = (id: string | null): Plugin | undefined => PLUGINS.find((p) => p.id === id)
