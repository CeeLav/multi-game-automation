import React, { useMemo, useState } from 'react'
import { Plus, Search, X } from 'lucide-react'
import type { CatalogResponse, NodeTemplate } from '../types'

interface Props {
  open: boolean
  targetPhase: 'steps' | 'finally'
  catalog: CatalogResponse | null
  onClose: () => void
  onPick: (node: NodeTemplate) => void
}

const CAT_LABELS: Record<string, string> = {
  lifecycle: '启动与关闭',
  daily: '日常任务',
  onetime: '玩法与一次性任务',
  custom: '项目增强节点',
  trigger: '实时触发辅助',
  system: '流程与通知',
  debug: '调试与测试',
}

const CAT_ORDER = ['lifecycle', 'daily', 'onetime', 'custom', 'trigger', 'system', 'debug']

export const NodeLibraryModal: React.FC<Props> = ({ open, targetPhase, catalog, onClose, onPick }) => {
  const [toolTab, setToolTab] = useState<string>('all')
  const [query, setQuery] = useState('')
  const [showDebug, setShowDebug] = useState(false)

  const grouped = useMemo(() => {
    if (!catalog) return []
    const q = query.trim().toLowerCase()
    const filtered = catalog.nodes.filter((n) => {
      if (!showDebug && n.category === 'debug' && !q) return false
      if (toolTab !== 'all' && n.tool_id !== toolTab) return false
      if (!q) return true
      return (
        n.title.toLowerCase().includes(q) ||
        n.task_key.toLowerCase().includes(q) ||
        n.description.toLowerCase().includes(q)
      )
    })

    const map = new Map<string, NodeTemplate[]>()
    for (const n of filtered) {
      const arr = map.get(n.category) || []
      arr.push(n)
      map.set(n.category, arr)
    }

    return CAT_ORDER.filter((c) => map.has(c)).map((c) => ({
      category: c,
      label: CAT_LABELS[c] || c,
      items: map.get(c)!,
    }))
  }, [catalog, toolTab, query, showDebug])

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 backdrop-blur-sm md:items-center md:p-4">
      <div className="flex max-h-[88vh] w-full max-w-2xl flex-col rounded-t-2xl border border-slate-800 bg-surface-950 shadow-2xl md:rounded-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3.5">
          <div>
            <h3 className="text-base font-semibold text-white">
              添加节点到{targetPhase === 'finally' ? '收尾阶段 (Finally)' : '主流程 (Steps)'}
            </h3>
            <p className="text-xs text-slate-400">
              包含 OK-NTE、OK-AP、OK-SPA 全部反射功能节点及系统控制节点
            </p>
          </div>
          <button
            onClick={onClose}
            className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-800/80 text-slate-300 hover:bg-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Search & Tool Filter */}
        <div className="space-y-2.5 border-b border-slate-800/80 px-4 py-3">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索任务名、功能（如：磨坊、体力、钓鱼、咖啡、喷泉）..."
              className="w-full rounded-xl border border-slate-700 bg-surface-900 py-2.5 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div className="flex items-center gap-2 overflow-x-auto pb-0.5">
            <button
              onClick={() => setToolTab('all')}
              className={`shrink-0 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                toolTab === 'all' ? 'bg-indigo-500 text-white' : 'bg-surface-900 text-slate-300'
              }`}
            >
              全部 ({catalog?.nodes.length || 0})
            </button>
            {catalog?.tools.map((t) => (
              <button
                key={t.id}
                onClick={() => setToolTab(t.id)}
                className={`shrink-0 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                  toolTab === t.id ? 'bg-indigo-500 text-white' : 'bg-surface-900 text-slate-300'
                }`}
              >
                {t.short_name} ({t.nodes.length})
              </button>
            ))}
            <button
              onClick={() => setShowDebug((v) => !v)}
              className={`ml-auto shrink-0 rounded-lg border px-2.5 py-1.5 text-[11px] ${
                showDebug ? 'border-amber-500/50 text-amber-300' : 'border-slate-700 text-slate-400'
              }`}
            >
              {showDebug ? '隐藏调试节点' : '显示调试节点'}
            </button>
          </div>
        </div>

        {/* List */}
        <div className="flex-1 space-y-4 overflow-y-auto p-4 pb-safe">
          {grouped.length === 0 ? (
            <div className="py-12 text-center text-sm text-slate-400">没有匹配的节点</div>
          ) : (
            grouped.map((g) => (
              <div key={g.category} className="space-y-2">
                <div className="text-xs font-semibold tracking-wider text-slate-400">
                  {g.label} ({g.items.length})
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {g.items.map((node) => {
                    const badgeColor =
                      node.tool_id === 'ok-nte'
                        ? 'bg-indigo-500/20 text-indigo-300 border-indigo-500/30'
                        : node.tool_id === 'ok-ap'
                          ? 'bg-sky-500/20 text-sky-300 border-sky-500/30'
                          : node.tool_id === 'ok-spa'
                            ? 'bg-amber-500/20 text-amber-300 border-amber-500/30'
                          : 'bg-slate-700/60 text-slate-300 border-slate-600'
                    return (
                      <button
                        key={node.id}
                        type="button"
                        onClick={() => onPick(node)}
                        className="group flex items-start justify-between gap-2 rounded-xl border border-slate-800 bg-surface-900/90 p-3 text-left transition-all hover:border-indigo-500/60 hover:bg-surface-800 active:scale-[0.99]"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${badgeColor}`}>
                              {node.tool_id === 'ok-nte'
                                ? '异环'
                                : node.tool_id === 'ok-ap'
                                  ? '蓝原'
                                  : node.tool_id === 'ok-spa'
                                    ? '白银'
                                    : '通用'}
                            </span>
                            <span className="truncate text-sm font-medium text-slate-100">{node.title}</span>
                          </div>
                          {node.description && (
                            <div className="mt-1 truncate text-[11px] text-slate-400">{node.description}</div>
                          )}
                          {node.fields.length > 0 && (
                            <div className="mt-1.5 text-[10px] text-indigo-300/80">
                              含 {node.fields.length} 项可编辑配置
                            </div>
                          )}
                        </div>
                        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-slate-800 text-slate-300 group-hover:bg-indigo-500 group-hover:text-white">
                          <Plus className="h-4 w-4" />
                        </div>
                      </button>
                    )
                  })}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}
