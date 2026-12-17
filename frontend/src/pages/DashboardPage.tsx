import React, { useEffect, useState } from 'react'
import {
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  FileText,
  Image as ImageIcon,
  Play,
  Plus,
  SkipForward,
  Square,
  Trash2,
  XCircle,
} from 'lucide-react'
import { api } from '../api'
import type { FlowDoc, RunRecord, ScheduleItem, TwinStatus } from '../types'

interface Props {
  flows: FlowDoc[]
  runs: RunRecord[]
  activeRunId: string | null
  liveLogs: string[]
  twin: TwinStatus | null
  onRefresh: () => void
  onGoFlows: (flowId: string) => void
  onGoTwin: () => void
  onToast: (msg: string, isErr?: boolean) => void
}

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日']

const STATUS_BADGE: Record<string, { text: string; cls: string }> = {
  running: { text: '运行中', cls: 'bg-indigo-500/20 text-indigo-300 border-indigo-500/40' },
  completed: { text: '已完成', cls: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40' },
  skipped: { text: '已跳过', cls: 'bg-slate-700/60 text-slate-300 border-slate-600' },
  unconfirmed: { text: '待核实', cls: 'bg-amber-500/20 text-amber-300 border-amber-500/40' },
  failed: { text: '失败', cls: 'bg-rose-500/20 text-rose-300 border-rose-500/40' },
  cancelled: { text: '已停止', cls: 'bg-slate-700/60 text-slate-400 border-slate-600' },
}

export const DashboardPage: React.FC<Props> = ({
  flows,
  runs,
  activeRunId,
  liveLogs,
  twin,
  onRefresh,
  onGoFlows,
  onGoTwin,
  onToast,
}) => {
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null)
  const [runDetail, setRunDetail] = useState<RunRecord | null>(null)
  const [logModal, setLogModal] = useState<{ title: string; text: string } | null>(null)
  const [imgModal, setImgModal] = useState<string | null>(null)

  const [schedules, setSchedules] = useState<ScheduleItem[]>([])
  const [showNewSched, setShowNewSched] = useState(false)
  const [schedForm, setSchedForm] = useState({
    name: '每日自动清日常',
    flow_id: '',
    time_of_day: '06:30',
    days_of_week: [1, 2, 3, 4, 5, 6, 7],
    auto_start_twin: true,
    after_action: 'disconnect' as 'keep' | 'disconnect' | 'stop',
  })

  const activeRun = runs.find((r) => r.id === activeRunId) || null

  const loadSchedules = async () => {
    try {
      const list = await api.listSchedules()
      setSchedules(list)
    } catch {}
  }

  useEffect(() => {
    loadSchedules()
  }, [])

  useEffect(() => {
    if (!schedForm.flow_id && flows.length) {
      setSchedForm((f) => ({ ...f, flow_id: flows[0].id }))
    }
  }, [flows])

  const handleStartFlow = async (flow: FlowDoc) => {
    try {
      await api.startRun({ flow_id: flow.id })
      onToast(`已启动「${flow.name}」`)
      onRefresh()
    } catch (err: any) {
      onToast(err.message || '启动失败', true)
    }
  }

  const handleStopRun = async () => {
    try {
      const r = await api.stopRun()
      onToast(r.message)
    } catch (err: any) {
      onToast(err.message || '停止失败', true)
    }
  }

  const toggleExpandRun = async (rid: string) => {
    if (expandedRunId === rid) {
      setExpandedRunId(null)
      setRunDetail(null)
      return
    }
    setExpandedRunId(rid)
    try {
      const detail = await api.getRun(rid)
      setRunDetail(detail)
    } catch (err: any) {
      onToast(err.message || '读取详情失败', true)
    }
  }

  const openLogFile = async (rid: string, filename: string) => {
    try {
      const txt = await api.getRunLog(rid, filename)
      setLogModal({ title: filename, text: txt || '（日志为空）' })
    } catch (err: any) {
      onToast(err.message || '读取日志失败', true)
    }
  }

  const handleCreateSchedule = async () => {
    if (!schedForm.flow_id || !schedForm.name.trim()) return
    try {
      await api.createSchedule({ ...schedForm, enabled: true })
      setShowNewSched(false)
      loadSchedules()
      onToast('定时任务已创建')
    } catch (err: any) {
      onToast(err.message || '创建失败', true)
    }
  }

  return (
    <div className="space-y-5">
      {/* Top Status Strip */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
        <button
          onClick={onGoTwin}
          className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-surface-900 p-4 text-left transition-colors hover:border-slate-700"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs text-slate-400">桌面分身</span>
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                twin?.state === 'active'
                  ? 'bg-emerald-400 shadow-[0_0_8px_#34d399]'
                  : twin?.state === 'disconnected'
                    ? 'bg-amber-400'
                    : 'bg-slate-600'
              }`}
            />
          </div>
          <div className="mt-2 text-base font-semibold text-white">
            {twin?.state === 'active'
              ? `已连接 · 会话 ${twin.session_id}`
              : twin?.state === 'disconnected'
                ? `已断连 · 会话 ${twin.session_id}`
                : '未开启'}
          </div>
          <div className="mt-1 truncate text-[11px] text-slate-400">
            {twin?.running_games?.length
              ? `运行中：${twin.running_games.map((g) => g.name).join('、')}`
              : '点击查看分身预览与控制'}
          </div>
        </button>

        <div className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-surface-900 p-4">
          <span className="text-xs text-slate-400">执行器状态</span>
          <div className="mt-2 text-base font-semibold text-white">
            {activeRun ? '正在执行 Flow' : '空闲待命'}
          </div>
          <div className="mt-1 truncate text-[11px] text-slate-400">
            {activeRun ? activeRun.flow_name : `已保存 ${flows.length} 套流程`}
          </div>
        </div>

        <div className="col-span-2 flex flex-col justify-between rounded-2xl border border-slate-800 bg-surface-900 p-4 md:col-span-1">
          <span className="text-xs text-slate-400">已配置定时任务</span>
          <div className="mt-2 text-base font-semibold text-white">
            {schedules.filter((s) => s.enabled).length} 个启用中
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            到点自动开分身 → 跑流程 → 按策略收尾
          </div>
        </div>
      </div>

      {/* Active Running Panel */}
      {activeRun && (
        <section className="rounded-2xl border border-indigo-500/50 bg-indigo-950/20 p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-indigo-400" />
                <h2 className="text-base font-semibold text-white">{activeRun.flow_name}</h2>
              </div>
              <p className="text-xs text-indigo-200/70">开始时间：{activeRun.started_at}</p>
            </div>
            <button
              onClick={handleStopRun}
              className="flex items-center gap-1.5 rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white shadow hover:bg-rose-500"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              停止运行
            </button>
          </div>

          <div className="space-y-1.5">
            {activeRun.steps.map((s, idx) => {
              const badge = STATUS_BADGE[s.status] || STATUS_BADGE.running
              return (
                <div
                  key={idx}
                  className="flex items-center justify-between gap-2 rounded-xl border border-slate-800/80 bg-surface-950/70 px-3 py-2"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-medium text-slate-100">{s.title || s.task}</span>
                      {s.phase === 'finally' && (
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">收尾</span>
                      )}
                    </div>
                    {s.detail && <p className="truncate text-[11px] text-slate-400">{s.detail}</p>}
                  </div>
                  <span className={`shrink-0 rounded-lg border px-2 py-0.5 text-[11px] font-medium ${badge.cls}`}>
                    {badge.text}
                  </span>
                </div>
              )
            })}
          </div>

          {liveLogs.length > 0 && (
            <div className="max-h-36 overflow-y-auto rounded-xl bg-black/50 p-2.5 font-mono text-[11px] text-slate-300">
              {liveLogs.slice(-30).map((line, i) => (
                <div key={i} className="leading-relaxed">
                  {line}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Quick Launch Flows */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-200">一键启动流程</h2>
          <span className="text-xs text-slate-500">命令行无界面执行</span>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {flows.map((flow) => (
            <div
              key={flow.id}
              className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-surface-900 p-4"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <h3 className="text-base font-semibold text-white">{flow.name}</h3>
                  <span className="shrink-0 rounded-lg bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">
                    {flow.steps.filter((s) => s.enabled).length} 步
                  </span>
                </div>
                <p className="mt-1 line-clamp-2 text-xs text-slate-400">
                  {flow.description ||
                    flow.steps
                      .filter((s) => s.enabled)
                      .map((s) => s.title || s.task)
                      .join(' → ')}
                </p>
              </div>
              <div className="mt-4 flex items-center gap-2">
                <button
                  disabled={!!activeRunId}
                  onClick={() => handleStartFlow(flow)}
                  className="flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-indigo-600 py-2.5 text-xs font-semibold text-white shadow transition-colors hover:bg-indigo-500 disabled:opacity-40"
                >
                  <Play className="h-3.5 w-3.5 fill-current" />
                  立即运行
                </button>
                <button
                  onClick={() => onGoFlows(flow.id)}
                  className="rounded-xl border border-slate-700 bg-surface-950 px-3.5 py-2.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                >
                  编排
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Schedules */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <CalendarClock className="h-4 w-4 text-indigo-400" />
            <h2 className="text-sm font-semibold text-slate-200">无人值守定时计划</h2>
          </div>
          <button
            onClick={() => setShowNewSched((v) => !v)}
            className="flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            <Plus className="h-3.5 w-3.5" />
            新建定时
          </button>
        </div>

        {showNewSched && (
          <div className="rounded-2xl border border-indigo-500/40 bg-surface-900 p-4 space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <input
                value={schedForm.name}
                onChange={(e) => setSchedForm({ ...schedForm, name: e.target.value })}
                placeholder="计划名称"
                className="rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white"
              />
              <select
                value={schedForm.flow_id}
                onChange={(e) => setSchedForm({ ...schedForm, flow_id: e.target.value })}
                className="rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white"
              >
                {flows.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </select>
              <input
                type="time"
                value={schedForm.time_of_day}
                onChange={(e) => setSchedForm({ ...schedForm, time_of_day: e.target.value })}
                className="rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white"
              />
              <select
                value={schedForm.after_action}
                onChange={(e) => setSchedForm({ ...schedForm, after_action: e.target.value as any })}
                className="rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white"
              >
                <option value="keep">跑完后：保持分身连接</option>
                <option value="disconnect">跑完后：断连分身（推荐）</option>
                <option value="stop">跑完后：彻底结束分身</option>
              </select>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {WEEKDAYS.map((label, idx) => {
                const day = idx + 1
                const on = schedForm.days_of_week.includes(day)
                return (
                  <button
                    key={day}
                    type="button"
                    onClick={() =>
                      setSchedForm({
                        ...schedForm,
                        days_of_week: on
                          ? schedForm.days_of_week.filter((d) => d !== day)
                          : [...schedForm.days_of_week, day].sort(),
                      })
                    }
                    className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                      on ? 'bg-indigo-500 text-white' : 'bg-surface-950 text-slate-400'
                    }`}
                  >
                    周{label}
                  </button>
                )
              })}
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setShowNewSched(false)}
                className="rounded-xl bg-slate-800 px-3.5 py-2 text-xs text-slate-300"
              >
                取消
              </button>
              <button
                onClick={handleCreateSchedule}
                className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white"
              >
                保存计划
              </button>
            </div>
          </div>
        )}

        {schedules.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 p-4 text-center text-xs text-slate-500">
            暂无定时任务，点击右上角「新建定时」可配置每日自动清日常
          </div>
        ) : (
          <div className="space-y-2">
            {schedules.map((s) => (
              <div
                key={s.id}
                className="flex items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-surface-900 px-4 py-3"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-bold text-indigo-300">{s.time_of_day}</span>
                    <span className="truncate text-sm font-medium text-white">{s.name}</span>
                  </div>
                  <div className="mt-0.5 text-[11px] text-slate-400">
                    Flow：{flows.find((f) => f.id === s.flow_id)?.name || s.flow_id} ·{' '}
                    {s.days_of_week.length === 7
                      ? '每天'
                      : `周${s.days_of_week.map((d) => WEEKDAYS[d - 1]).join('/')}`}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={async () => {
                      await api.updateSchedule(s.id, { ...s, enabled: !s.enabled })
                      loadSchedules()
                    }}
                    className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
                      s.enabled ? 'bg-indigo-500' : 'bg-slate-700'
                    }`}
                  >
                    <span
                      className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                        s.enabled ? 'translate-x-6' : 'translate-x-1'
                      }`}
                    />
                  </button>
                  <button
                    onClick={async () => {
                      await api.deleteSchedule(s.id)
                      loadSchedules()
                    }}
                    className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-rose-400"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Run History */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-slate-400" />
            <h2 className="text-sm font-semibold text-slate-200">运行历史记录</h2>
          </div>
          <span className="text-xs text-slate-500">点击展开查看日志与截图</span>
        </div>
        <div className="space-y-2">
          {runs.slice(0, 20).map((run) => {
            const badge = STATUS_BADGE[run.status] || STATUS_BADGE.completed
            const expanded = expandedRunId === run.id
            const detail = expanded && runDetail?.id === run.id ? runDetail : run
            return (
              <div
                key={run.id}
                className="overflow-hidden rounded-2xl border border-slate-800 bg-surface-900"
              >
                <button
                  onClick={() => toggleExpandRun(run.id)}
                  className="flex w-full items-center justify-between gap-2 px-4 py-3 text-left hover:bg-surface-800/50"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-sm font-medium text-white">{run.flow_name}</span>
                      <span className={`shrink-0 rounded-md border px-1.5 py-0.5 text-[10px] font-medium ${badge.cls}`}>
                        {badge.text}
                      </span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-400">
                      {run.started_at.replace('T', ' ').slice(0, 19)} · {run.steps?.length || 0} 步
                    </div>
                  </div>
                  {expanded ? (
                    <ChevronUp className="h-4 w-4 shrink-0 text-slate-400" />
                  ) : (
                    <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
                  )}
                </button>

                {expanded && (
                  <div className="space-y-3 border-t border-slate-800 bg-surface-950/60 p-3.5">
                    {detail.error && (
                      <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-2.5 text-xs text-rose-200">
                        {detail.error}
                      </div>
                    )}
                    <div className="space-y-1.5">
                      {(detail.steps || []).map((st, idx) => {
                        const sb = STATUS_BADGE[st.status] || STATUS_BADGE.completed
                        return (
                          <div
                            key={idx}
                            className="flex items-start justify-between gap-2 rounded-xl border border-slate-800/70 bg-surface-900/70 px-3 py-2"
                          >
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-1.5 text-xs font-medium text-slate-100">
                                {st.status === 'completed' ? (
                                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                                ) : st.status === 'skipped' ? (
                                  <SkipForward className="h-3.5 w-3.5 text-slate-400" />
                                ) : (
                                  <XCircle className="h-3.5 w-3.5 text-rose-400" />
                                )}
                                <span>{st.title || st.task}</span>
                              </div>
                              {st.detail && <p className="mt-0.5 text-[11px] text-slate-400">{st.detail}</p>}
                            </div>
                            <span className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] ${sb.cls}`}>
                              {sb.text}
                            </span>
                          </div>
                        )
                      })}
                    </div>

                    {detail.log_files && detail.log_files.length > 0 && (
                      <div className="space-y-1.5">
                        <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-400">
                          <FileText className="h-3.5 w-3.5" /> 步骤日志
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {detail.log_files.map((lf) => (
                            <button
                              key={lf}
                              onClick={() => openLogFile(detail.id, lf)}
                              className="rounded-lg border border-slate-700 bg-surface-900 px-2.5 py-1 text-[11px] text-slate-300 hover:border-indigo-500"
                            >
                              {lf}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {detail.screenshots && detail.screenshots.length > 0 && (
                      <div className="space-y-1.5">
                        <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-400">
                          <ImageIcon className="h-3.5 w-3.5" /> 运行/失败截图 ({detail.screenshots.length})
                        </div>
                        <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
                          {detail.screenshots.slice(0, 12).map((sc) => {
                            const url = `/api/v1/runs/${encodeURIComponent(detail.id)}/screenshots/${sc}`
                            return (
                              <button
                                key={sc}
                                onClick={() => setImgModal(url)}
                                className="overflow-hidden rounded-lg border border-slate-700 bg-black"
                              >
                                <img src={url} alt={sc} className="aspect-video w-full object-cover" loading="lazy" />
                              </button>
                            )
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      </section>

      {/* Log Viewer Modal */}
      {logModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-3 backdrop-blur-sm">
          <div className="flex max-h-[85vh] w-full max-w-3xl flex-col rounded-2xl border border-slate-700 bg-surface-950">
            <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
              <span className="truncate font-mono text-xs font-semibold text-white">{logModal.title}</span>
              <button
                onClick={() => setLogModal(null)}
                className="rounded-lg bg-slate-800 px-3 py-1 text-xs text-slate-200"
              >
                关闭
              </button>
            </div>
            <pre className="flex-1 overflow-auto p-4 font-mono text-[11px] leading-relaxed text-slate-300 whitespace-pre-wrap">
              {logModal.text}
            </pre>
          </div>
        </div>
      )}

      {/* Screenshot Lightbox */}
      {imgModal && (
        <div
          onClick={() => setImgModal(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/90 p-3"
        >
          <img src={imgModal} alt="screenshot" className="max-h-[90vh] max-w-full rounded-xl shadow-2xl" />
        </div>
      )}
    </div>
  )
}
