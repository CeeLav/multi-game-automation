import React, { useEffect, useState } from 'react'
import { Play, RotateCcw, Save, Sliders, Wrench, X } from 'lucide-react'
import { api } from '../api'
import type { FlowStep, NodeTemplate } from '../types'
import { DynamicSchemaForm } from './DynamicSchemaForm'

interface Props {
  step: FlowStep | null
  phase: 'steps' | 'finally'
  template: NodeTemplate | null
  onClose: () => void
  onUpdate: (next: FlowStep) => void
  onRunSingle: (step: FlowStep) => void
  onToast: (msg: string, isErr?: boolean) => void
}

export const NodeConfigDrawer: React.FC<Props> = ({
  step,
  phase,
  template,
  onClose,
  onUpdate,
  onRunSingle,
  onToast,
}) => {
  const [tab, setTab] = useState<'config' | 'policy'>('config')
  const [toolDefaults, setToolDefaults] = useState<Record<string, any>>({})
  const [syncingTool, setSyncingTool] = useState(false)

  useEffect(() => {
    if (!step) return
    setTab('config')
    if (template?.config_file) {
      api
        .getTaskConfig(step.tool, step.task)
        .then((res) => setToolDefaults(res.effective_config || {}))
        .catch(() => setToolDefaults(template?.saved_config || template?.default_config || {}))
    } else {
      setToolDefaults(template?.default_config || {})
    }
  }, [step?.id, step?.tool, step?.task])

  if (!step) return null

  const effectiveValues = {
    ...(template?.default_config || {}),
    ...toolDefaults,
    ...(step.config_overrides || {}),
  }

  const handleFieldChange = (key: string, val: any) => {
    onUpdate({
      ...step,
      config_overrides: {
        ...(step.config_overrides || {}),
        [key]: val,
      },
    })
  }

  const handleResetOverrides = () => {
    onUpdate({ ...step, config_overrides: {} })
    onToast('已重置为工具默认配置')
  }

  const handleSaveToToolDefault = async () => {
    if (!template?.config_file) return
    setSyncingTool(true)
    try {
      await api.saveTaskConfig(step.tool, step.task, effectiveValues)
      setToolDefaults(effectiveValues)
      onToast(`已同步写入 ${step.tool.toUpperCase()} 工具默认配置`)
    } catch (err: any) {
      onToast(err.message || '写入失败', true)
    } finally {
      setSyncingTool(false)
    }
  }

  const overrideCount = Object.keys(step.config_overrides || {}).length

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 backdrop-blur-sm md:items-center md:justify-end">
      <div className="flex max-h-[90vh] w-full flex-col rounded-t-2xl border border-slate-800 bg-surface-950 shadow-2xl md:h-full md:max-h-none md:max-w-lg md:rounded-l-2xl md:rounded-tr-none">
        {/* Top bar */}
        <div className="flex items-start justify-between gap-3 border-b border-slate-800 px-4 py-3.5">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span
                className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                  step.tool === 'ok-nte'
                    ? 'bg-indigo-500/20 text-indigo-300'
                    : step.tool === 'ok-ap'
                      ? 'bg-sky-500/20 text-sky-300'
                      : step.tool === 'ok-spa'
                        ? 'bg-amber-500/20 text-amber-300'
                      : 'bg-slate-700 text-slate-300'
                }`}
              >
                {step.tool}
              </span>
              <h3 className="truncate text-base font-semibold text-white">
                {template?.title || (step.title !== step.task && step.title) || "当前版本不可用的任务"}
              </h3>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              {template?.description || (!template && "此任务在当前版本的节点库中不可用。")}
            </p>
          </div>
          <button
            onClick={onClose}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-slate-800 text-slate-300 hover:bg-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Tabs */}
        <div className="grid grid-cols-2 gap-1.5 border-b border-slate-800 px-4 py-2.5">
          <button
            onClick={() => setTab('config')}
            className={`flex items-center justify-center gap-1.5 rounded-xl py-2 text-xs font-medium transition-colors ${
              tab === 'config' ? 'bg-indigo-500 text-white' : 'bg-surface-900 text-slate-300'
            }`}
          >
            <Sliders className="h-3.5 w-3.5" />
            任务配置 {overrideCount > 0 ? `(${overrideCount})` : ''}
          </button>
          <button
            onClick={() => setTab('policy')}
            className={`flex items-center justify-center gap-1.5 rounded-xl py-2 text-xs font-medium transition-colors ${
              tab === 'policy' ? 'bg-indigo-500 text-white' : 'bg-surface-900 text-slate-300'
            }`}
          >
            <Wrench className="h-3.5 w-3.5" />
            运行策略 & 试跑
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          {tab === 'config' && !template ? (
            <p className="rounded-xl border border-slate-800 bg-surface-900 p-4 text-sm text-slate-300">
              当前版本没有加载此节点的配置。
            </p>
          ) : tab === 'config' ? (
            <>
              <div className="rounded-xl border border-indigo-500/25 bg-indigo-950/20 px-3 py-2 text-xs text-indigo-200/90 leading-relaxed">
                修改默认仅作为本 Flow 节点的局部覆写生效，不污染其他流程；如需同步为工具全局配置，可点下方「同步到工具默认」。
              </div>
              <DynamicSchemaForm
                fields={template?.fields || []}
                values={effectiveValues}
                overrides={step.config_overrides || {}}
                onChange={handleFieldChange}
              />
            </>
          ) : (
            <div className="space-y-3">
              <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-surface-900 p-3.5">
                <div>
                  <div className="text-sm font-medium text-white">启用此节点</div>
                  <div className="text-xs text-slate-400">关闭后运行 Flow 时会自动跳过</div>
                </div>
                <button
                  type="button"
                  onClick={() => onUpdate({ ...step, enabled: !step.enabled })}
                  className={`relative inline-flex h-7 w-12 items-center rounded-full transition-colors ${
                    step.enabled ? 'bg-indigo-500' : 'bg-slate-700'
                  }`}
                >
                  <span
                    className={`inline-block h-5 w-5 transform rounded-full bg-white transition-transform ${
                      step.enabled ? 'translate-x-6' : 'translate-x-1'
                    }`}
                  />
                </button>
              </div>

              {phase !== 'finally' && (
                <div className="rounded-xl border border-slate-800 bg-surface-900 p-3.5 space-y-2">
                  <label className="text-sm font-medium text-white">失败/未确认时的策略</label>
                  <div className="grid grid-cols-2 gap-2">
                    {[
                      { v: 'continue', label: '继续后续节点' },
                      { v: 'stop', label: '中止主流程' },
                    ].map((opt) => (
                      <button
                        key={opt.v}
                        type="button"
                        onClick={() => onUpdate({ ...step, on_error: opt.v as 'continue' | 'stop' })}
                        className={`rounded-xl border py-2.5 text-xs font-medium ${
                          step.on_error === opt.v
                            ? 'border-indigo-400 bg-indigo-500/20 text-indigo-200'
                            : 'border-slate-700 bg-surface-950 text-slate-400'
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div className="rounded-xl border border-slate-800 bg-surface-900 p-3.5 space-y-2">
                <label className="text-sm font-medium text-white">失败自动重试次数</label>
                <p className="text-xs text-slate-400">例如循环磨坊可设 1~2 次，偶发界面超时会自动重跑。</p>
                <div className="flex gap-2">
                  {[0, 1, 2, 3].map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => onUpdate({ ...step, retry: n })}
                      className={`flex-1 rounded-xl border py-2 text-xs font-semibold ${
                        step.retry === n
                          ? 'border-indigo-400 bg-indigo-500/20 text-indigo-200'
                          : 'border-slate-700 bg-surface-950 text-slate-400'
                      }`}
                    >
                      {n === 0 ? '不重试' : `${n} 次`}
                    </button>
                  ))}
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-surface-900 p-3.5 space-y-2">
                <div className="flex items-center justify-between">
                  <label className="text-sm font-medium text-white">超时上限（秒）</label>
                  <button
                    type="button"
                    onClick={() => onUpdate({ ...step, timeout_sec: step.timeout_sec === null ? 900 : null })}
                    className={`rounded-lg px-2 py-1 text-xs ${
                      step.timeout_sec === null ? 'bg-emerald-500/20 text-emerald-300' : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {step.timeout_sec === null ? '当前：无上限' : '设为无上限'}
                  </button>
                </div>
                {step.timeout_sec !== null && (
                  <input
                    type="number"
                    min={30}
                    value={step.timeout_sec}
                    onChange={(e) => onUpdate({ ...step, timeout_sec: Math.max(30, parseInt(e.target.value || '900', 10)) })}
                    className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100"
                  />
                )}
              </div>

              <button
                type="button"
                onClick={() => onRunSingle(step)}
                disabled={!template}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-600 py-3 text-sm font-semibold text-white shadow hover:bg-emerald-500 active:scale-[0.99] disabled:opacity-50"
              >
                <Play className="h-4 w-4" />
                单独试跑此节点（命令行无界面）
              </button>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 px-4 py-3 pb-safe">
          {overrideCount > 0 && (
            <button
              type="button"
              onClick={handleResetOverrides}
              className="flex items-center gap-1.5 rounded-xl border border-slate-700 bg-surface-900 px-3 py-2.5 text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              重置覆写
            </button>
          )}
          {template?.config_file && (
            <button
              type="button"
              disabled={syncingTool}
              onClick={handleSaveToToolDefault}
              className="flex items-center gap-1.5 rounded-xl border border-sky-500/40 bg-sky-500/15 px-3 py-2.5 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {syncingTool ? '写入中...' : '同步到工具默认'}
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="ml-auto rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            完成
          </button>
        </div>
      </div>
    </div>
  )
}
