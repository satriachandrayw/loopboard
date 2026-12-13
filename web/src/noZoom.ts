// iOS Safari ignores `user-scalable=no` and `maximum-scale` since iOS 10, so the viewport tag alone
// does not stop pinch zoom. Cancel the pinch itself: WebKit's gesture events, and any touchmove with
// more than one finger. One-finger moves (scrolling, the sidebar resizer, drags) pass through;
// double-tap zoom is off through `touch-action: manipulation` in index.css.
const GESTURES = ['gesturestart', 'gesturechange', 'gestureend'] as const
const OPTS: AddEventListenerOptions = { passive: false }

const cancel = (e: Event) => e.preventDefault()
const cancelPinch = (e: Event) => {
  if ((e as TouchEvent).touches?.length > 1) e.preventDefault()
}

export function blockPinchZoom(target: Document = document): () => void {
  for (const type of GESTURES) target.addEventListener(type, cancel, OPTS)
  target.addEventListener('touchmove', cancelPinch, OPTS)
  return () => {
    for (const type of GESTURES) target.removeEventListener(type, cancel, OPTS)
    target.removeEventListener('touchmove', cancelPinch, OPTS)
  }
}
