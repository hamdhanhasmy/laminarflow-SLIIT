/** Small hooks for the live investigation view. Display only. */
import { useEffect, useState } from 'react'

const reducedMotion = () =>
  typeof window.matchMedia !== 'function' || window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** Ticks while active so live durations update. */
export function useNow(active: boolean, intervalMs = 250): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => setNow(Date.now()), intervalMs)
    return () => clearInterval(timer)
  }, [active, intervalMs])
  return now
}

/**
 * Reveals real text as it arrives. Only messages that arrive during a live run animate;
 * reopened cases and reduced-motion users see the full text at once.
 */
export function useReveal(text: string, animate: boolean): string {
  const [animated] = useState(() => animate && !reducedMotion())
  const [count, setCount] = useState(0)
  useEffect(() => {
    if (!animated) return
    let frame = 0
    let shown = 0
    const step = () => {
      shown = Math.min(text.length, shown + 5)
      setCount(shown)
      if (shown < text.length) frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [text, animated])
  return animated ? text.slice(0, count) : text
}

export function formatDuration(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms) || ms < 0) return '—'
  const seconds = ms / 1000
  if (seconds < 120) return `${seconds.toFixed(1)} s`
  return `${Math.floor(seconds / 60)}m ${String(Math.floor(seconds % 60)).padStart(2, '0')}s`
}
