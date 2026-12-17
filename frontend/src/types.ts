export interface ConfigFieldSchema {
  key: string
  label: string
  field_type: 'boolean' | 'integer' | 'number' | 'string' | 'select' | 'multi_select' | 'text' | 'list' | 'json'
  default: any
  description: string
  options?: any[]
  sub_configs?: Record<string, string[]>
  min?: number
  max?: number
}

export interface NodeTemplate {
  id: string
  tool_id: string
  task_key: string
  class_name: string
  module?: string
  title: string
  description: string
  group_name?: string
  category: 'lifecycle' | 'daily' | 'onetime' | 'custom' | 'trigger' | 'debug' | 'system'
  config_file: string | null
  default_config: Record<string, any>
  saved_config: Record<string, any>
  fields: ConfigFieldSchema[]
  default_timeout_sec: number | null
}

export interface ToolCatalogGroup {
  id: string
  name: string
  short_name: string
  color: string
  version: string
  installed: boolean
  errors: string[]
  nodes: NodeTemplate[]
}

export interface CatalogResponse {
  tools: ToolCatalogGroup[]
  nodes: NodeTemplate[]
}

export interface FlowStep {
  id: string
  tool: string
  task: string
  title?: string
  enabled: boolean
  on_error: 'continue' | 'stop'
  retry: number
  timeout_sec: number | null
  config_overrides: Record<string, any>
}

export interface FlowDoc {
  id: string
  schema_version?: number
  name: string
  description: string
  steps: FlowStep[]
  finally: FlowStep[]
  updated_at?: number
}

export interface RunStepRecord {
  index?: number
  id?: string
  tool?: string
  task: string
  title?: string
  phase: string
  status: 'running' | 'completed' | 'skipped' | 'failed' | 'unconfirmed' | 'cancelled'
  detail: string
  attempts?: number
  log_file?: string
  started_at?: string
  finished_at?: string | null
}

export interface RunRecord {
  id: string
  flow_id: string | null
  flow_name: string
  trigger: string
  status: 'running' | 'completed' | 'failed' | 'cancelled'
  started_at: string
  finished_at: string | null
  log_dir: string | null
  steps: RunStepRecord[]
  error: string | null
  log_files?: string[]
  screenshots?: string[]
}

export interface TwinStatus {
  state: 'active' | 'disconnected' | 'closed'
  session_id: number | null
  child_sessions_enabled: boolean
  agent_online: boolean
  width: number
  height: number
  foreground_process: string
  foreground_title: string
  running_games: { pid: number; exe: string; name: string }[]
  active_run_id: string | null
  saved_account: string
  host_state: any
}

export interface ToolUpdateInfo {
  id: string
  name: string
  repo: string
  install_dir: string
  installed: boolean
  current_version: string
  latest_version: string | null
  release_notes: string
  release_url: string
  published_at: string | null
  last_checked_at: string | null
  last_upgraded_at: string | null
  update_available: boolean
  active_job: ToolJob | null
}

export interface ToolJob {
  id: string
  tool_id: string
  action: string
  target_version: string | null
  status: 'running' | 'completed' | 'failed'
  stage: string
  progress: number
  message: string
  started_at: string
  finished_at: string | null
  error: string | null
}

export interface ScheduleItem {
  id: string
  name: string
  flow_id: string
  enabled: boolean
  time_of_day: string
  days_of_week: number[]
  auto_start_twin: boolean
  after_action: 'keep' | 'disconnect' | 'stop'
  last_run_at: string | null
  last_run_id: string | null
}

export interface PlatformSettings {
  proxy_mode: 'system' | 'custom' | 'direct'
  proxy_url: string
  ap_exe_path: string
  sp_game_path: string
  dingtalk_webhook: string
  default_stream_quality: 'eco' | 'balanced' | 'hd'
  auto_start_twin_on_run: boolean
}
