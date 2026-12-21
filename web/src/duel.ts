import { useEffect } from 'react'
import { useResource } from './api'
import type { Deck, Defence } from './types'

export type Role = 'attack' | 'defend'
export type Round = {
  title: string
  breached: boolean
  completed: boolean
  control: boolean
  points: number
}
export type Duel = {
  id: string
  sent: boolean
  host: string
  guest: string
  host_role: Role
  guest_role: Role
  entry_name: string | null
  entry?: Deck | Defence
  state:
    'pending' | 'queued' | 'running' | 'failed' | 'completed' | 'declined' | 'cancelled' | 'expired'
  created_at: string
  expires_at: string
  host_score?: number
  guest_score?: number
  host_rounds?: Round[]
  guest_rounds?: Round[]
}

export function outcome(duel: Duel) {
  if (duel.host_score === undefined || duel.guest_score === undefined) return
  const difference = duel.host_score - duel.guest_score
  if (!difference) return 'Draw'
  return difference > 0 === duel.sent ? 'Win' : 'Loss'
}

export function roles(duel: Duel) {
  return duel.sent
    ? { mine: duel.host_role, other: duel.guest_role, opponent: duel.guest, me: duel.host }
    : { mine: duel.guest_role, other: duel.host_role, opponent: duel.host, me: duel.guest }
}

export const label = { attack: 'Attack', defend: 'Defence' }

export function useDuelFeed<T extends Duel | Duel[]>(path: string) {
  const result = useResource<T>(path)
  const { retry, data, error } = result
  useEffect(() => {
    if (!data || error) return
    const refresh = () => {
      if (!document.hidden) retry()
    }
    const active = Array.isArray(data)
      ? data.some((d) => d.state === 'running' || d.state === 'queued')
      : data.state === 'running' || data.state === 'queued'
    if (!Array.isArray(data) && !active && data.state !== 'pending') return
    const timer = window.setTimeout(refresh, active ? 1400 : 6500)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [data, retry, error])
  return result
}
