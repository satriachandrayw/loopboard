import type { ReactNode } from 'react'

// One name/value row of a Properties panel (`dl.props`), shared by the task and epic pages.
export default function Prop({ name, children }: { name: string; children: ReactNode }) {
  return <div className="prop"><dt>{name}</dt><dd>{children}</dd></div>
}
