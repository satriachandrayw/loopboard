import { useCallback, useEffect, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { Picker } from '../components/ProjectBar'
import { CHOOSE_PROJECT_EVENT } from '../projectNav'
import './projectStatus.css'

// The Projects tab before any project was opened on the device (navigation D2, issue #41): the project picker,
// open, over one plain line. A choice opens that project's status, which is remembered from then on; closing the
// picker leaves the line, never a project chosen for him. Projects again opens the picker again.
export default function ChooseProject() {
  const [open, setOpen] = useState(true)
  const close = useCallback(() => setOpen(false), [])
  useEffect(() => {
    const reopen = () => setOpen(true)
    window.addEventListener(CHOOSE_PROJECT_EVENT, reopen)
    return () => window.removeEventListener(CHOOSE_PROJECT_EVENT, reopen)
  }, [])
  return (
    <main className="screen status-page choose-project">
      <nav className="pbar" aria-label="Project">
        <button type="button" className="pb-pick" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className="pb-name">Choose a project</span><ChevronDown aria-hidden="true" />
        </button>
        {open && <Picker project="" screen="status" onClose={close} />}
      </nav>
      <div className="sp-body">
        <p className="sp-head">No project chosen yet. Choose one to see its status.</p>
      </div>
    </main>
  )
}
