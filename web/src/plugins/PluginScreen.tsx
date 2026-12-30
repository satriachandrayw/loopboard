import { Component, Suspense, useContext, useEffect } from 'react'
import type { ReactNode } from 'react'
import { navHref } from '../nav'
import { pluginById } from './index'
import { PluginsContext } from './on'

// A fault in a plugin's page, or its code that can't be loaded, ends here: the menu and the board go on.
class Guard extends Component<{ name: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <main className="screen">
        <p className="plugin-failed" role="alert">
          {`${this.props.name} can't be shown. The rest of Loopboard works. `}
          <button type="button" className="chip" onClick={() => window.location.reload()}>Reload</button>
        </p>
      </main>
    )
  }
}

export default function PluginScreen({ id }: { id: string }) {
  const on = useContext(PluginsContext)
  const plugin = pluginById(id)
  const off = !plugin || (Array.isArray(on) && !on.includes(plugin))
  // Off, its address is one nobody knows, which leads to the board as any other.
  useEffect(() => { if (off) window.location.replace(navHref({ screen: 'board' })) }, [off])
  if (off || on === 'asking') return <main className="screen" />
  const Page = plugin.page
  return <Guard name={plugin.name}><Suspense fallback={<main className="screen" />}><Page /></Suspense></Guard>
}
