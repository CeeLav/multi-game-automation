import React, { useMemo, useState } from 'react'
import {
  ArrowDown,
  ArrowUp,
  Copy,
  Layers,
  Play,
  Plus,
  Save,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react'
import { api } from '../api'
import { NodeConfigDrawer } from '../components/NodeConfigDrawer'
import { NodeLibraryModal } from '../components/NodeLibraryModal'
import type { CatalogResponse, FlowDoc, FlowStep, NodeTemplate } from '../types'

interface Props {
  flows: FlowDoc[]
  initialFlowId: string | null
  catalog: CatalogResponse | null
  activeRunId: string | null
  onFlowsChanged: () => Promise<void>
  onRunStarted: () => void
  onToast: (msg: string, isErr?: boolean) => void
}

function summarizeOverrides(step: FlowStep, template: NodeTemplate | null): string[] {
  const tags: string[] = []
  const ov = step.config_overrides || {}
  const keys = Object.keys(ov)
  if (!keys.length) return tags

  // Special friendly summary for HomeMillTask (show enabled products)
  if (step.task === 'HomeMillTask') {
    const merged = { ...(template?.saved_config || {}), ...ov }
    const enabledProds = Object.entries(merged)
      .filter(([k, v]) => k.startsWith('生产·') && v === true)
      .map(([k]) => k.replace('生产·', ''))
    if (enabledProds.length) tags.push(`磨粉：${enabledProds.slice(0, 3).join('/')}${enabledProds.length > 3 ? ` 等${enabledProds.length}种` : ''}`)
    if (merged['循环执行']) tags.push('循环磨完')
    return tags
  }

  for (const [k, v] of Object.entries(ov).slice(0, 3)) {
    if (typeof v === 'boolean') tags.push(`${k}: ${v ? '开' : '关'}`)
    else if (Array.isArray(v)) tags.push(`${k}: ${v.length}项`)
    else tags.push(`${k}: ${String(v)}`)
  }
  if (keys.length > 3) tags.push(`+${keys.length - 3}项`)
  return tags
}

export const FlowsPage: React.FC<Props> = ({
  flows,
  initialFlowId,
  catalog,
  activeRunId,
  onFlowsChanged,
  onRunStarted,
  onToast,
}) => {
  const [selectedId, setSelectedId] = useState(initialFlowId)
  const [editedFlow, setEditedFlow] = useState<FlowDoc | null>(null)
  const [saving, setSaving] = useState(false)

  const [libraryPhase, setLibraryPhase] = useState<'steps' | 'finally' | null>(null)
  const [editingRef, setEditingRef] = useState<{ phase: 'steps' | 'finally'; index: number } | null>(null)

  const nodeMap = useMemo(() => {
    const m = new Map<string, NodeTemplate>()
    for (const n of catalog?.nodes || []) {
      m.set(`${n.tool_id}:${n.task_key}`, n)
      m.set(n.task_key, n)
    }
    return m
  }, [catalog])

  const selectedFlow = flows.find((flow) => flow.id === selectedId) ?? flows[0] ?? null
  const draft = editedFlow ?? selectedFlow
  const isNew = draft?.id === ''
  const canSave = !!draft?.name.trim() && (draft.steps.length > 0 || draft.finally.length > 0)

  const selectFlow = (id: string | null) => {
    setSelectedId(id)
    setEditedFlow(null)
    setLibraryPhase(null)
    setEditingRef(null)
  }

  const handleCreateBlank = () => {
    setEditedFlow({ id: '', name: '', description: '', steps: [], finally: [] })
    setLibraryPhase(null)
    setEditingRef(null)
  }

  const patchDraft = (updater: (prev: FlowDoc) => FlowDoc) => {
    setEditedFlow((prev) => {
      const current = prev ?? selectedFlow
      return current ? updater(current) : null
    })
  }

  const handleSave = async () => {
    if (!draft || !canSave) return null
    setSaving(true)
    try {
      const payload = {
        name: draft.name,
        description: draft.description,
        steps: draft.steps,
        finally: draft.finally,
      }
      const saved = isNew ? await api.createFlow(payload) : await api.updateFlow(draft.id, payload)
      await onFlowsChanged()
      selectFlow(saved.id)
      onToast(`已保存「${saved.name}」`)
      return saved
    } catch (err: any) {
      onToast(err.message || '保存失败', true)
      return null
    } finally {
      setSaving(false)
    }
  }

  const handleCreateDualTemplate = async () => {
    try {
      const created = await api.createFlow({
        name: '双游连肝（异环 + 蓝原）',
        description: '同一个分身依次清理异环日常与蓝色星原日常',
        steps: [
          { id: 's1', tool: 'ok-nte', task: 'nte.start', enabled: true, on_error: 'stop', retry: 1, timeout_sec: 420, config_overrides: {} },
          { id: 's2', tool: 'ok-nte', task: 'AnomalyTask', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 3600, config_overrides: { 任务类型: '经验与甲硬币', 具体奖励目标: '甲硬币', 领取奖励次数: 0 } },
          { id: 's3', tool: 'ok-nte', task: 'nte.coffee_income_only', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 300, config_overrides: {} },
          { id: 's4', tool: 'ok-nte', task: 'ElymsDailyGiftTask', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 600, config_overrides: {} },
          { id: 's5', tool: 'ok-nte', task: 'DailyClaimTask', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 600, config_overrides: {} },
          { id: 's6', tool: 'ok-nte', task: 'nte.close', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 60, config_overrides: {} },
          { id: 's7', tool: 'ok-ap', task: 'ap.start', enabled: true, on_error: 'stop', retry: 1, timeout_sec: 420, config_overrides: {} },
          { id: 's8', tool: 'ok-ap', task: 'CommissionDailyTask', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 3600, config_overrides: {} },
          { id: 's9', tool: 'ok-ap', task: 'SeedShopTask', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 600, config_overrides: {} },
          { id: 's10', tool: 'ok-ap', task: 'ap.harvest_only', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 600, config_overrides: {} },
          { id: 's11', tool: 'ok-ap', task: 'HomeOrderTask', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 600, config_overrides: {} },
          { id: 's12', tool: 'ok-ap', task: 'ClaimDailyTask', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 600, config_overrides: {} },
          { id: 's13', tool: 'ok-ap', task: 'HomeMillTask', enabled: true, on_error: 'continue', retry: 2, timeout_sec: null, config_overrides: { 先执行家园每日收菜: false, 循环执行: true } },
        ],
        finally: [
          { id: 'f1', tool: 'ok-nte', task: 'nte.close', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 60, config_overrides: {} },
          { id: 'f2', tool: 'ok-ap', task: 'ap.close', enabled: true, on_error: 'continue', retry: 0, timeout_sec: 60, config_overrides: {} },
        ],
      })
      await onFlowsChanged()
      selectFlow(created.id)
      onToast('已创建「双游连肝」模板 Flow')
    } catch (err: any) {
      onToast(err.message || '创建失败', true)
    }
  }

  const handleDuplicate = async () => {
    if (!draft) return
    try {
      const created = await api.createFlow({
        name: `${draft.name} (副本)`,
        description: draft.description,
        steps: draft.steps,
        finally: draft.finally,
      })
      await onFlowsChanged()
      selectFlow(created.id)
      onToast('已复制新 Flow')
    } catch (err: any) {
      onToast(err.message || '复制失败', true)
    }
  }

  const handleDelete = async () => {
    if (!draft?.id) return
    if (!window.confirm(`确定删除 Flow「${draft.name}」吗？`)) return
    try {
      await api.deleteFlow(draft.id)
      await onFlowsChanged()
      selectFlow(null)
      onToast('已删除 Flow')
    } catch (err: any) {
      onToast(err.message || '删除失败', true)
    }
  }

  const handlePickNode = (node: NodeTemplate) => {
    if (!draft || !libraryPhase) return
    const newStep: FlowStep = {
      id: `n_${Date.now().toString(36)}`,
      tool: node.tool_id,
      task: node.task_key,
      title: node.title,
      enabled: true,
      on_error: node.category === 'lifecycle' && node.task_key.endsWith('.start') ? 'stop' : 'continue',
      retry: 0,
      timeout_sec: node.default_timeout_sec,
      config_overrides: {},
    }
    const target = libraryPhase
    patchDraft((prev) => ({
      ...prev,
      [target]: [...prev[target], newStep],
    }))
    setLibraryPhase(null)
    onToast(`已添加节点「${node.title}」`)
  }

  const moveStep = (phase: 'steps' | 'finally', idx: number, delta: number) => {
    patchDraft((prev) => {
      const arr = [...prev[phase]]
      const nextIdx = idx + delta
      if (nextIdx < 0 || nextIdx >= arr.length) return prev
      const [item] = arr.splice(idx, 1)
      arr.splice(nextIdx, 0, item)
      return { ...prev, [phase]: arr }
    })
  }

  const removeStep = (phase: 'steps' | 'finally', idx: number) => {
    patchDraft((prev) => ({
      ...prev,
      [phase]: prev[phase].filter((_, i) => i !== idx),
    }))
  }

  const handleRunCurrent = async () => {
    if (!draft?.id) return
    if (editedFlow && !(await handleSave())) return
    try {
      await api.startRun({ flow_id: draft.id })
      onToast(`已启动「${draft.name}」`)
      onRunStarted()
    } catch (err: any) {
      onToast(err.message || '启动失败', true)
    }
  }

  const handleRunSingle = async (step: FlowStep) => {
    try {
      await api.startRun({ single_step: step })
      setEditingRef(null)
      onToast(`开始单节点试跑：${step.title || step.task}`)
      onRunStarted()
    } catch (err: any) {
      onToast(err.message || '启动失败', true)
    }
  }

  const editingStep =
    draft && editingRef ? draft[editingRef.phase][editingRef.index] || null : null
  const editingTemplate = editingStep
    ? nodeMap.get(`${editingStep.tool}:${editingStep.task}`) || nodeMap.get(editingStep.task) || null
    : null

  const renderPhaseList = (phase: 'steps' | 'finally', heading: string, hint: string) => {
    if (!draft) return null
    const list = draft[phase]
    return (
      <div className="space-y-2.5">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-slate-200">{heading}</h3>
            <p className="text-[11px] text-slate-500">{hint}</p>
          </div>
          <button
            onClick={() => setLibraryPhase(phase)}
            className="flex items-center gap-1 rounded-xl bg-indigo-600/90 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" />
            添加节点
          </button>
        </div>

        {list.length === 0 ? (
          <button
            onClick={() => setLibraryPhase(phase)}
            className="w-full rounded-2xl border border-dashed border-slate-800 py-6 text-center text-xs text-slate-500 hover:border-indigo-500/50 hover:text-indigo-300"
          >
            点击添加节点到此阶段
          </button>
        ) : (
          <div className="space-y-2">
            {list.map((step, idx) => {
              const tpl = nodeMap.get(`${step.tool}:${step.task}`) || nodeMap.get(step.task) || null
              const tags = summarizeOverrides(step, tpl)
              const toolColor =
                step.tool === 'ok-nte'
                  ? 'border-l-indigo-500'
                  : step.tool === 'ok-ap'
                    ? 'border-l-sky-500'
                    : step.tool === 'ok-spa'
                      ? 'border-l-amber-500'
                    : 'border-l-slate-500'
              const toolBadge =
                step.tool === 'ok-nte'
                  ? 'bg-indigo-500/20 text-indigo-300'
                  : step.tool === 'ok-ap'
                    ? 'bg-sky-500/20 text-sky-300'
                    : step.tool === 'ok-spa'
                      ? 'bg-amber-500/20 text-amber-300'
                    : 'bg-slate-700 text-slate-300'

              return (
                <div
                  key={step.id}
                  className={`rounded-2xl border border-slate-800 border-l-4 ${toolColor} bg-surface-900 transition-opacity ${
                    step.enabled ? '' : 'opacity-50'
                  }`}
                >
                  <div className="flex items-start gap-2.5 p-3">
                    {/* Index & Order arrows */}
                    <div className="flex flex-col items-center gap-1 pt-0.5">
                      <button
                        disabled={idx === 0}
                        onClick={() => moveStep(phase, idx, -1)}
                        className="rounded bg-surface-950 p-1 text-slate-400 hover:text-white disabled:opacity-25"
                        title="上移"
                      >
                        <ArrowUp className="h-3.5 w-3.5" />
                      </button>
                      <span className="font-mono text-[10px] text-slate-500">{idx + 1}</span>
                      <button
                        disabled={idx === list.length - 1}
                        onClick={() => moveStep(phase, idx, 1)}
                        className="rounded bg-surface-950 p-1 text-slate-400 hover:text-white disabled:opacity-25"
                        title="下移"
                      >
                        <ArrowDown className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    {/* Main clickable area -> open config drawer */}
                    <button
                      type="button"
                      onClick={() => setEditingRef({ phase, index: idx })}
                      className="min-w-0 flex-1 text-left"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${toolBadge}`}>
                          {step.tool === 'ok-nte'
                            ? '异环'
                            : step.tool === 'ok-ap'
                              ? '蓝原'
                              : step.tool === 'ok-spa'
                                ? '白银'
                                : '通用'}
                        </span>
                        <span className="text-sm font-semibold text-white">
                          {tpl?.title || (step.title !== step.task && step.title) || "当前版本不可用的任务"}
                        </span>
                        {step.on_error === 'stop' && phase === 'steps' && (
                          <span className="rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] text-rose-300">
                            失败中止
                          </span>
                        )}
                        {step.retry > 0 && (
                          <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                            重试 {step.retry}次
                          </span>
                        )}
                      </div>

                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        {tags.length > 0 ? (
                          tags.map((t, i) => (
                            <span
                              key={i}
                              className="rounded-md border border-indigo-500/30 bg-indigo-950/40 px-2 py-0.5 text-[11px] text-indigo-200"
                            >
                              {t}
                            </span>
                          ))
                        ) : (
                          <span className="text-[11px] text-slate-500">
                            {tpl?.fields?.length
                              ? `点击编辑 ${tpl.fields.length} 项配置（当前沿用工具默认）`
                              : tpl?.description || (!tpl ? "当前版本不可用" : "")}
                          </span>
                        )}
                      </div>
                    </button>

                    {/* Right actions: toggle + config icon + delete */}
                    <div className="flex flex-col items-end gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          patchDraft((prev) => {
                            const arr = [...prev[phase]]
                            arr[idx] = { ...arr[idx], enabled: !arr[idx].enabled }
                            return { ...prev, [phase]: arr }
                          })
                        }
                        className={`relative inline-flex h-6 w-10 items-center rounded-full transition-colors ${
                          step.enabled ? 'bg-indigo-500' : 'bg-slate-700'
                        }`}
                      >
                        <span
                          className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                            step.enabled ? 'translate-x-5' : 'translate-x-1'
                          }`}
                        />
                      </button>
                      <div className="flex items-center gap-1">
                        <button
                          onClick={() => setEditingRef({ phase, index: idx })}
                          className="rounded-lg bg-slate-800 p-1.5 text-slate-300 hover:bg-indigo-500 hover:text-white"
                          title="编辑配置"
                        >
                          <SlidersHorizontal className="h-3.5 w-3.5" />
                        </button>
                        <button
                          onClick={() => removeStep(phase, idx)}
                          className="rounded-lg bg-slate-800 p-1.5 text-slate-400 hover:bg-rose-600 hover:text-white"
                          title="移除节点"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    )
  }

  return (
    <fieldset disabled={saving} className="min-w-0 space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <button
          onClick={handleCreateBlank}
          className="flex items-center gap-1 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
        >
          <Plus className="h-3.5 w-3.5" />
          新建配置
        </button>
        <button
          onClick={handleCreateDualTemplate}
          className="flex items-center gap-1 rounded-xl border border-dashed border-indigo-500/50 bg-indigo-950/20 px-3 py-2 text-xs font-medium text-indigo-300 hover:bg-indigo-950/40"
        >
          <Layers className="h-3.5 w-3.5" />
          双游连肝模板
        </button>
      </div>

      <div className="flex items-center gap-2 overflow-x-auto">
        {flows.map((f) => (
          <button
            key={f.id}
            onClick={() => selectFlow(f.id)}
            className={`shrink-0 rounded-xl border px-3.5 py-2 text-xs font-medium transition-colors ${
              draft?.id === f.id
                ? 'border-indigo-400 bg-indigo-500/20 text-white'
                : 'border-slate-800 bg-surface-900 text-slate-400 hover:text-slate-200'
            }`}
          >
            {f.name}
          </button>
        ))}
      </div>

      {draft ? (
        <>
          {/* Flow Meta + Action bar */}
          <div className="rounded-2xl border border-slate-800 bg-surface-900 p-4 space-y-3">
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <input
                value={draft.name}
                onChange={(e) => patchDraft((p) => ({ ...p, name: e.target.value }))}
                aria-label="配置名称"
                placeholder="配置名称"
                className="rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-sm font-semibold text-white focus:border-indigo-500 focus:outline-none"
              />
              <input
                value={draft.description}
                onChange={(e) => patchDraft((p) => ({ ...p, description: e.target.value }))}
                placeholder="备注说明（可选）"
                className="rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-200 focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                disabled={!editedFlow || !canSave}
                onClick={handleSave}
                className="flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-40"
              >
                <Save className="h-3.5 w-3.5" />
                {saving ? '保存中...' : isNew ? '保存配置' : editedFlow ? '保存修改' : '已保存'}
              </button>
              {isNew ? (
                <button
                  onClick={() => selectFlow(selectedId)}
                  className="rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-xs text-slate-300 hover:bg-slate-800"
                >
                  取消新建
                </button>
              ) : (
                <>
                  <button
                    disabled={!!activeRunId || !canSave}
                    onClick={handleRunCurrent}
                    className="flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
                  >
                    <Play className="h-3.5 w-3.5 fill-current" />
                    运行此 Flow
                  </button>
                  <button
                    onClick={handleDuplicate}
                    className="flex items-center gap-1.5 rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-xs text-slate-300 hover:bg-slate-800"
                  >
                    <Copy className="h-3.5 w-3.5" />
                    复制
                  </button>
                  <button
                    onClick={handleDelete}
                    className="ml-auto flex items-center gap-1 rounded-xl border border-rose-500/30 bg-rose-950/20 px-3 py-2 text-xs text-rose-300 hover:bg-rose-900/40"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    删除
                  </button>
                </>
              )}
            </div>
            {isNew && !canSave && (
              <p className="text-xs text-slate-400">填写配置名称并添加至少一个节点后保存。</p>
            )}
          </div>

          {renderPhaseList('steps', '主流程节点 (Steps)', '按从上到下顺序依次执行，点击任意节点编辑配置')}
          {renderPhaseList('finally', '收尾节点 (Finally)', '无论主流程成功、失败或手动停止，都会按顺序执行（如关闭游戏）')}
        </>
      ) : (
        <div className="rounded-2xl border border-slate-800 bg-surface-900 p-8 text-center text-sm text-slate-400">
          请选择或新建一个 Flow 开始编排
        </div>
      )}

      <NodeLibraryModal
        open={libraryPhase !== null}
        targetPhase={libraryPhase || 'steps'}
        catalog={catalog}
        onClose={() => setLibraryPhase(null)}
        onPick={handlePickNode}
      />

      <NodeConfigDrawer
        step={editingStep}
        phase={editingRef?.phase || 'steps'}
        template={editingTemplate}
        onClose={() => setEditingRef(null)}
        onUpdate={(nextStep) => {
          if (!editingRef) return
          patchDraft((prev) => {
            const arr = [...prev[editingRef.phase]]
            arr[editingRef.index] = nextStep
            return { ...prev, [editingRef.phase]: arr }
          })
        }}
        onRunSingle={handleRunSingle}
        onToast={onToast}
      />
    </fieldset>
  )
}
