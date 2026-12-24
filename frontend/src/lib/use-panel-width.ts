import { useState } from 'react'

export interface PanelLimits {
  min: number
  max: number
}

export const SIDEBAR_LIMITS: PanelLimits = { min: 192, max: 384 }
/** The largest part of the window that the sidebar takes. */
export const SIDEBAR_SHARE = 0.3

/** The width of a side panel in pixels, which this browser remembers. */
export function usePanelWidth(name: string, { min, max }: PanelLimits, getDefault: () => number) {
  const key = `panel-width-${name}`
  const [width, setWidth] = useState(() => {
    const saved = Number(localStorage.getItem(key))
    return saved ? Math.min(Math.max(saved, min), max) : getDefault()
  })

  function resize(next: number) {
    setWidth(next)
    localStorage.setItem(key, String(next))
  }

  function reset() {
    setWidth(getDefault())
    localStorage.removeItem(key)
  }

  return { width, resize, reset }
}
