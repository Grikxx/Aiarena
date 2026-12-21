import { AlertCircle, LoaderCircle, RotateCw } from 'lucide-react'
import type { ReactNode } from 'react'
import type { Rate } from './types'

export function Brand() {
  return (
    <span className="brand">
      <svg viewBox="0 0 32 36" fill="none" aria-hidden="true">
        <path d="M1 2h6v6h6V2h6v6h6V2h6v16q0 9-15 16Q1 27 1 18Z" fill="currentColor" />
        <path d="M8 14h16v5l-8 6-8-6Z" fill="#103630" />
      </svg>
      Aiarena
    </span>
  )
}

export function Loading({ children = 'Loading…' }: { children?: ReactNode }) {
  return (
    <div className="loading" role="status">
      <LoaderCircle className="spin" size={18} />
      {children}
    </div>
  )
}

export function Problem({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="problem" role="alert">
      <AlertCircle size={17} />
      <span>{message}</span>
      {retry && (
        <button className="text-button" onClick={retry}>
          <RotateCw size={15} />
          Retry
        </button>
      )}
    </div>
  )
}

export function percent(value: number | null) {
  if (value === null) return '—'
  return `${Number((value * 100).toFixed(1))}%`
}

export function interval(rate: Rate) {
  return rate.total ? `95% CI ${percent(rate.low)}–${percent(rate.high)}` : 'No observations'
}

export function cost(micros: number) {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
    maximumFractionDigits: 6,
  }).format(micros / 1_000_000)
}

export function dateLabel(value: string) {
  return new Date(value).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

export function readable(value: string) {
  return value
    .replaceAll('_', ' ')
    .replaceAll('-', ' ')
    .replace(/^./, (s) => s.toUpperCase())
}
