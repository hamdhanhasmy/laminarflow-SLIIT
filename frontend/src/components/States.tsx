import type { ReactNode } from 'react'
import type { Status } from '../lib/format'

export function LoadingState({ message = 'Loading…' }: { message?: string }) {
  return <p role="status" className="muted loading">{message}</p>
}

export function ErrorState({ message }: { message: string }) {
  return <div role="alert" className="error">{message}</div>
}

export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return <div className="empty"><h3>{title}</h3><p>{children}</p></div>
}

const ICONS: Record<Status, string> = { good: '✓', warning: '!', serious: '?', critical: '✕', neutral: '•' }

/** Status colour always ships with an icon and a text label, never colour alone. */
export function Badge({ status, children }: { status: Status; children: ReactNode }) {
  return <span className={`badge badge-${status}`}><span aria-hidden="true">{ICONS[status]}</span>{children}</span>
}
