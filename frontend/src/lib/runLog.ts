import { useQuery } from '@tanstack/react-query'
import { ApiError, api } from './auth'
import type { ISODate } from './types'

export type Tone = 'good' | 'bad' | 'warn' | 'neutral'
export type Note = { tone: Tone; title: string; text: string }

export type RunRow = {
  id: number; date: ISODate; started: string; part?: '' | 'am' | 'pm'
  running_min: number; longest_min: number; running_hr: number | null
  pace: number | null; above_s: number | null
}
export type RunLog = { ceiling: number; rows: RunRow[]; story: Note[] }

export type WindowStats = {
  days: 7 | 15 | 30; runs: number; running_min: number | null; longest_min: number | null
  running_hr: number | null; pace: number | null; above_s: number | null
}
export type RunBlock = {
  kind: 'run' | 'walk' | 'stop'; duration_s: number; hr_start: number | null
  hr_end: number | null; hr_max: number | null; pace: number | null
}
export type FreeRunReview = {
  verdict: string; runs_compared: number
  positives: Array<{ title: string; text: string }>
  negatives: Array<{ title: string; text: string }>
}
export type RunOverview =
  | { available: false }
  | {
      available: true; activity_id: number; date: ISODate; ceiling: number
      this_run: RunRow; blocks: RunBlock[]; windows: WindowStats[]
      checks: Note[]; compared: Note[]
      /** Block by block, and what came before the run. */
      coach?: Note[]
      /** "Plan not followed": this run against his own runs so far. */
      free_run?: boolean
      /** The planned session this run completed, if any. */
      workout_id?: number | null
      free_run_review?: FreeRunReview | null
      /** What to change next time. */
      tips?: Array<{ title: string; text: string }>
    }

async function optional<T>(path: string): Promise<T | null> {
  try {
    return await api<T>(path)
  } catch (error) {
    if (error instanceof ApiError && [404, 501, 502, 503, 504].includes(error.status)) return null
    throw error
  }
}

/** Health → Progress: every outdoor run, running parts only, plus the story in words. */
export const useRunLog = () =>
  useQuery({ queryKey: ['run-log'], queryFn: () => optional<RunLog>('/progress/runs/'), staleTime: 5 * 60_000 })

/** A run screen: the same overview for one activity. */
export const useRunOverview = (activityId: number | null) =>
  useQuery({
    queryKey: ['run-overview', activityId],
    queryFn: () => optional<RunOverview>(`/activities/${activityId}/overview/`),
    enabled: activityId != null,
    staleTime: 5 * 60_000,
  })

/** Today: the after-run overview for today's newest outdoor run. */
export const useTodayRunOverview = () =>
  useQuery({ queryKey: ['run-overview', 'today'], queryFn: () => optional<RunOverview>('/runs/today/overview/'), staleTime: 2 * 60_000 })

export type ZoneRow = {
  name: 'Z1' | 'Z2' | 'Z3' | 'Z4' | 'Z5'; garmin: [number, number] | null; app: [number, number] | null
  feel: string; does: string; stage: string; marks: string[]
}
export type ZonesGuide =
  | { available: false }
  | {
      available: true; max_hr: number; same: boolean; rows: ZoneRow[]
      numbers: Array<{ label: string; value: string; text: string }>
      explain: string[]
      focus: { title: string; points: Note[] }
    }

/** Today: the watch's zones beside the app's, his numbers, and what to focus on now. */
export const useZonesGuide = () =>
  useQuery({ queryKey: ['zones-guide'], queryFn: () => optional<ZonesGuide>('/zones/guide/'), staleTime: 10 * 60_000 })
