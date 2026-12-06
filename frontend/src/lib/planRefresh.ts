/** Plan → "Refresh plan": GET /plan/refresh/ (preview), POST /plan/refresh/apply/. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, json } from './auth'
import { invalidateAfterPlanChange } from './r16'
import type { Note } from './runLog'
import type { ISODate } from './types'

export type RefreshBrief = { title: string; duration_s: number; run_s: number; summary: string }

export type RefreshChange = {
  workout_id: number
  date: ISODate
  kind: string
  new_kind: string
  action: 'swap_easy' | 'lengthen' | 'shorten'
  reason: string
  proposed_s: number
  value_s: number
  min_s: number
  max_s: number
  before: RefreshBrief
  after: RefreshBrief
}

export type PlanRefresh = {
  has_plan: boolean
  state: 'ease' | 'hold' | 'progress' | 'on_track'
  headline: string
  advice: string
  findings: Note[]
  window: { start: ISODate; end: ISODate }
  kept: Array<{ workout_id: number; date: ISODate; title: string; reason: string }>
  changes: RefreshChange[]
}

export type RefreshPick = { workout_id: number; value_s: number }

export type RefreshApplied = {
  applied: RefreshChange[]
  failed: Array<{ workout_id: number; detail: string }>
  watch: { updated: number; pending: number; failed: number }
}

/** `values`: {workout_id: running seconds} the athlete set; the preview follows them. */
export const usePlanRefresh = (enabled: boolean, values: Record<number, number> = {}) => {
  const param = Object.entries(values).map(([id, s]) => `${id}:${Math.round(s)}`).join(',')
  return useQuery({
    queryKey: ['plan-refresh', param],
    queryFn: () => api<PlanRefresh>(`/plan/refresh/${param ? `?values=${param}` : ''}`),
    enabled,
    staleTime: 0,
    placeholderData: (prev) => prev,
  })
}

export function useApplyRefresh() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (changes: RefreshPick[]) =>
      api<RefreshApplied>('/plan/refresh/apply/', { method: 'POST', ...json({ changes }) }),
    onSuccess: () => {
      invalidateAfterPlanChange(client)
      client.invalidateQueries({ queryKey: ['plan-refresh'] })
    },
  })
}
