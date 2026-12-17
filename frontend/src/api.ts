import type {
  CatalogResponse,
  FlowDoc,
  FlowStep,
  PlatformSettings,
  RunRecord,
  ScheduleItem,
  ToolJob,
  ToolUpdateInfo,
  TwinStatus,
} from './types'

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  })
  if (res.status === 401) window.location.replace('/login')
  if (!res.ok) {
    let msg = `请求失败 (${res.status})`
    try {
      const data = await res.json()
      if (data?.detail) msg = String(data.detail)
    } catch {
      const txt = await res.text()
      if (txt) msg = txt
    }
    throw new Error(msg)
  }
  const ct = res.headers.get('content-type') || ''
  if (ct.includes('application/json')) return res.json()
  return (await res.text()) as unknown as T
}

export function wsUrl(path: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}${path}`
}

export const api = {
  // Catalog & task configs
  getCatalog: (force = false) => req<CatalogResponse>(`/api/v1/catalog?force=${force}`),
  refreshCatalog: (toolId: string) => req(`/api/v1/catalog/${toolId}/refresh`, { method: 'POST' }),
  getTaskConfig: (toolId: string, taskKey: string) =>
    req<{ effective_config: Record<string, any>; saved_config: Record<string, any>; default_config: Record<string, any>; config_file: string | null }>(
      `/api/v1/tools/${toolId}/tasks/${encodeURIComponent(taskKey)}/config`
    ),
  saveTaskConfig: (toolId: string, taskKey: string, values: Record<string, any>) =>
    req(`/api/v1/tools/${toolId}/tasks/${encodeURIComponent(taskKey)}/config`, {
      method: 'PUT',
      body: JSON.stringify({ values }),
    }),

  // Flows
  listFlows: () => req<FlowDoc[]>('/api/v1/flows'),
  getFlow: (id: string) => req<FlowDoc>(`/api/v1/flows/${encodeURIComponent(id)}`),
  createFlow: (payload: Partial<FlowDoc>) =>
    req<FlowDoc>('/api/v1/flows', { method: 'POST', body: JSON.stringify(payload) }),
  updateFlow: (id: string, payload: Partial<FlowDoc>) =>
    req<FlowDoc>(`/api/v1/flows/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteFlow: (id: string) => req(`/api/v1/flows/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  // Runs
  listRuns: (limit = 40) => req<{ active_run_id: string | null; runs: RunRecord[] }>(`/api/v1/runs?limit=${limit}`),
  getRun: (id: string) => req<RunRecord>(`/api/v1/runs/${encodeURIComponent(id)}`),
  startRun: (payload: { flow_id?: string; single_step?: Partial<FlowStep>; inline_flow?: Partial<FlowDoc> }) =>
    req<RunRecord>('/api/v1/runs', { method: 'POST', body: JSON.stringify(payload) }),
  stopRun: () => req<{ ok: boolean; message: string }>('/api/v1/runs/stop', { method: 'POST' }),
  getRunLog: (runId: string, filename: string) =>
    req<string>(`/api/v1/runs/${encodeURIComponent(runId)}/logs/${encodeURIComponent(filename)}`),

  // Twin
  getTwinStatus: () => req<TwinStatus>('/api/v1/twin/status'),
  startTwin: () => req<TwinStatus>('/api/v1/twin/start', { method: 'POST' }),
  reconnectTwin: () => req<TwinStatus>('/api/v1/twin/reconnect', { method: 'POST' }),
  disconnectTwin: () => req<TwinStatus>('/api/v1/twin/disconnect', { method: 'POST' }),
  stopTwin: () => req<TwinStatus>('/api/v1/twin/stop', { method: 'POST' }),
  focusTwinGame: () => req<{ ok: boolean; detail: string }>('/api/v1/twin/focus-game', { method: 'POST' }),
  sendTwinInput: (ev: Record<string, any>) =>
    req('/api/v1/twin/input', { method: 'POST', body: JSON.stringify(ev) }),
  saveTwinCredentials: (account: string, password: string) =>
    req<{ ok: boolean; saved_account: string }>('/api/v1/twin/credentials', {
      method: 'PUT',
      body: JSON.stringify({ account, password }),
    }),
  clearTwinCredentials: () => req('/api/v1/twin/credentials', { method: 'DELETE' }),

  // Tools updater
  listTools: () => req<{ tools: ToolUpdateInfo[]; jobs: ToolJob[] }>('/api/v1/tools'),
  checkToolUpdate: (toolId: string) =>
    req<ToolUpdateInfo>(`/api/v1/tools/${toolId}/check-update`, { method: 'POST' }),
  upgradeTool: (toolId: string, target_version?: string) =>
    req<ToolJob>(`/api/v1/tools/${toolId}/upgrade`, {
      method: 'POST',
      body: JSON.stringify({ target_version }),
    }),

  // Schedules
  listSchedules: () => req<ScheduleItem[]>('/api/v1/schedules'),
  createSchedule: (payload: Partial<ScheduleItem>) =>
    req<ScheduleItem>('/api/v1/schedules', { method: 'POST', body: JSON.stringify(payload) }),
  updateSchedule: (id: string, payload: Partial<ScheduleItem>) =>
    req<ScheduleItem>(`/api/v1/schedules/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteSchedule: (id: string) => req(`/api/v1/schedules/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  // Settings
  getSettings: () => req<PlatformSettings>('/api/v1/settings'),
  updateSettings: (patch: Partial<PlatformSettings>) =>
    req<PlatformSettings>('/api/v1/settings', { method: 'PUT', body: JSON.stringify(patch) }),
}
