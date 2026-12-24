import { type KeyboardEvent, type PointerEvent, useRef } from 'react'

import type { PanelLimits, usePanelWidth } from '@/lib/use-panel-width'
import { cn } from '@/lib/utils'

const KEY_STEP_PX = 16

interface ResizeHandleProps {
  label: string
  /** The edge of the panel that moves. */
  edge: 'left' | 'right'
  panel: ReturnType<typeof usePanelWidth>
  limits: PanelLimits
  /** How wide the panel can be in this window, so that the conversation stays readable. */
  getRoom: () => number
}

/** The edge of a side panel. Drag it, or use the arrow keys. A double-click resets the width. */
export function ResizeHandle({ label, edge, panel, limits, getRoom }: ResizeHandleProps) {
  const start = useRef({ x: 0, width: 0 })
  const direction = edge === 'right' ? 1 : -1

  const fit = (width: number) =>
    Math.round(Math.max(limits.min, Math.min(width, limits.max, getRoom())))

  function handlePointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return
    event.currentTarget.setPointerCapture(event.pointerId)
    start.current = { x: event.clientX, width: fit(panel.width) }
  }

  function handlePointerMove(event: PointerEvent<HTMLDivElement>) {
    // A click without a movement must not save a width.
    if (!event.currentTarget.hasPointerCapture(event.pointerId) || event.movementX === 0) return
    panel.resize(fit(start.current.width + direction * (event.clientX - start.current.x)))
  }

  function handleKeyDown(event: KeyboardEvent) {
    const width = fit(panel.width)
    const widths: Record<string, number> = {
      ArrowLeft: width - direction * KEY_STEP_PX,
      ArrowRight: width + direction * KEY_STEP_PX,
      Home: limits.min,
      End: limits.max,
    }
    const next = widths[event.key]
    if (next === undefined) return
    event.preventDefault()
    panel.resize(fit(next))
  }

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={Math.round(panel.width)}
      aria-valuemin={limits.min}
      aria-valuemax={limits.max}
      title="Drag to resize, double-click to reset"
      tabIndex={0}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onKeyDown={handleKeyDown}
      onDoubleClick={panel.reset}
      className={cn(
        'absolute inset-y-0 z-20 w-3 cursor-col-resize touch-none outline-none select-none',
        'after:absolute after:inset-y-0 after:left-1/2 after:w-0.75 after:-translate-x-1/2 after:transition-colors after:duration-150',
        'hover:after:bg-input focus-visible:after:bg-ring active:after:bg-ring',
        edge === 'right' ? '-right-1.5' : '-left-1.5',
      )}
    />
  )
}
