import { useReveal } from '../lib/live'

/** Turns the agents' evidence handles (E1, E2, ...) into links to the evidence cards. */
export function RefText({ text, refs }: { text: string; refs: Map<string, string> }) {
  const byRef = new Map([...refs].map(([id, ref]) => [ref, id]))
  const parts = text.split(/\b(E\d+)\b/)
  return <>{parts.map((part, i) => {
    const id = i % 2 === 1 ? byRef.get(part) : undefined
    return id ? <a key={i} className="ref-link" href={`#evidence-${id}`}>{part}</a> : part
  })}</>
}

export function RevealText({ text, refs, animate }: { text: string; refs: Map<string, string>; animate: boolean }) {
  const shown = useReveal(text, animate)
  return <><RefText text={shown} refs={refs} />{shown.length < text.length && <span className="caret" aria-hidden="true" />}</>
}
