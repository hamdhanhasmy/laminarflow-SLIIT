import type { ReactNode } from 'react'

export function LoadingState({ message = 'Loading…' }: { message?: string }) {
  return <p role="status" className="muted">{message}</p>
}

export function ErrorState({ message }: { message: string }) {
  return <div role="alert" className="error">{message}</div>
}

export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return <div className="empty"><h3>{title}</h3><p>{children}</p></div>
}
