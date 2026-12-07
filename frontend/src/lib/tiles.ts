/** Today's tile grid (Today + Health merged) and the run-progress page behind it. */
import { useQuery } from '@tanstack/react-query'
import { api } from './auth'
import type { Note } from './runLog'

export type TileTone = 'good' | 'bad' | 'neutral' | null

export type Tile = {
  key: string
  title: string
  /** The stat's full page. */
  to: string
  value: string | number | null
  unit: string
  sub: string
  tone: TileTone
  /** Last 7 days, oldest first (null = no data that day). */
  spark: Array<number | null> | null
  rows: Array<{ label: string; value: string | number | null; unit: string; tone?: TileTone }>
}

export const useTodayTiles = () =>
  useQuery({
    queryKey: ['today-tiles'],
    queryFn: () => api<{ tiles: Tile[] }>('/today/tiles/'),
    staleTime: 60_000,
  })

export type ProgressRow = {
  id: number | null
  date: string
  kind: string | null
  running_min: number
  longest_min: number
  running_hr: number | null
  pace_s: number | null
  beats_per_km: number | null
  drift: number | null
  hard_pct: number | null
}

export type ProgressType = {
  type: 'long' | 'easy' | 'hard'
  label: string
  goal: string
  last: ProgressRow
  compared_with: number
  verdict: string
  points: Note[]
  runs: ProgressRow[]
}

export type RunProgress = {
  latest: { type: string; label: string; date: string; verdict: string; points: Note[] } | null
  types: ProgressType[]
}

export const useRunProgress = () =>
  useQuery({ queryKey: ['run-progress'], queryFn: () => api<RunProgress>('/health/run-progress/') })
