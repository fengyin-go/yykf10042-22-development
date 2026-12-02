/** 租约交接接口封装：会话操作、剧本复演与 S08 交接视图。 */
import { request } from './client'

export type HandoverEntry = {
  ok: boolean
  message: string
  action?: string
  entry?: Record<string, unknown>
  receipt?: Record<string, unknown> | null
  session_id?: string
  now?: number
  expired_lease_ids?: number[]
}

export type ReplayResult = {
  ok: boolean
  name: string
  logs: string[]
  failures: string[]
}

export type HandoverView = {
  schedule_id: number
  route_code: string
  mode: string
  mode_advice: string
  active_lease_crew: string | null
  active_lease_round: number | null
  expires_at: number | null
  now: number
  completed_crew: string | null
  completed_round: number | null
  receipt_code: string | null
  waiting_gate: string | null
  berth_status: string
  can_apply_berth: boolean
  can_claim_lease: boolean
  active_lease_count: number
}

export type Snapshot = {
  now: number
  schedules: Record<string, unknown>[]
  leases: Record<string, unknown>[]
  reports: Record<string, unknown>[]
  receipts: Record<string, unknown>[]
  late_materials: Record<string, unknown>[]
  onsite_records: Record<string, unknown>[]
  berths: Record<string, unknown>[]
}

const ROOT = '/api/handover'

async function post(path: string, payload: Record<string, unknown>): Promise<HandoverEntry> {
  const response = await request(`${ROOT}${path}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as HandoverEntry
}

export function createSession(start = 0): Promise<HandoverEntry> {
  return post('/sessions', { start })
}

export function registerSchedule(
  sessionId: string, planDate: string, routeCode: string, crew: string,
): Promise<HandoverEntry> {
  return post('/schedules', {
    session_id: sessionId, plan_date: planDate, route_code: routeCode, crew,
  })
}

export function claimLease(
  sessionId: string, scheduleId: number, crew: string, ttl: number,
): Promise<HandoverEntry> {
  return post('/leases/claim', {
    session_id: sessionId, schedule_id: scheduleId, crew, ttl,
  })
}

export function submitReport(
  sessionId: string, scheduleId: number, credentialCode: string,
  result: string, reportCode: string,
): Promise<HandoverEntry> {
  return post('/reports/submit', {
    session_id: sessionId, schedule_id: scheduleId,
    credential_code: credentialCode, result, report_code: reportCode,
  })
}

export function confirmReport(
  sessionId: string, scheduleId: number, credentialCode: string, reportId: number,
): Promise<HandoverEntry> {
  return post('/reports/confirm', {
    session_id: sessionId, schedule_id: scheduleId,
    credential_code: credentialCode, report_id: reportId,
  })
}

export function resolveReport(
  sessionId: string, scheduleId: number, reportId: number, accepted: boolean,
): Promise<HandoverEntry> {
  return post('/reports/resolve', {
    session_id: sessionId, schedule_id: scheduleId, report_id: reportId, accepted,
  })
}

export function onsiteSignoff(
  sessionId: string, scheduleId: number, credentialCode: string,
  reportId: number, pointName: string,
): Promise<HandoverEntry> {
  return post('/onsite/signoff', {
    session_id: sessionId, schedule_id: scheduleId, credential_code: credentialCode,
    report_id: reportId, point_name: pointName,
  })
}

export function onsiteArchive(
  sessionId: string, pointName: string, archiveListId: string, listedReportIds: number[],
): Promise<HandoverEntry> {
  return post('/onsite/archive', {
    session_id: sessionId, point_name: pointName,
    archive_list_id: archiveListId, listed_report_ids: listedReportIds,
  })
}

export function applyBerth(
  sessionId: string, scheduleId: number, credentialCode: string,
): Promise<HandoverEntry> {
  return post('/berths/apply', {
    session_id: sessionId, schedule_id: scheduleId, credential_code: credentialCode,
  })
}

export function tickClock(sessionId: string, delta: number): Promise<HandoverEntry> {
  return post('/clock/tick', { session_id: sessionId, delta })
}

export async function runReplay(name: string): Promise<ReplayResult> {
  const response = await request(`${ROOT}/replays`, {
    method: 'POST',
    body: JSON.stringify({ name }),
  })
  if (!response.ok) throw new Error(`复演接口返回 ${response.status}`)
  return (await response.json()) as ReplayResult
}

export async function getSnapshot(sessionId: string): Promise<Snapshot> {
  const response = await request(`${ROOT}/sessions/${sessionId}/snapshot`)
  if (!response.ok) throw new Error('快照读取失败')
  return (await response.json()) as Snapshot
}

export async function getView(sessionId: string, scheduleId: number): Promise<HandoverView> {
  const response = await request(`${ROOT}/sessions/${sessionId}/view?schedule_id=${scheduleId}`)
  if (!response.ok) throw new Error('交接视图读取失败')
  return (await response.json()) as HandoverView
}
