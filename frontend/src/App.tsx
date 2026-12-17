import React, { useCallback, useEffect, useState } from 'react'
import { Activity, LogOut, Monitor, Package, Square, Workflow } from 'lucide-react'
import { api, wsUrl } from './api'
import { DashboardPage } from './pages/DashboardPage'
import { FlowsPage } from './pages/FlowsPage'
import { ToolsPage } from './pages/ToolsPage'
import { TwinPage } from './pages/TwinPage'
import type { CatalogResponse, FlowDoc, RunRecord, ToolJob, ToolUpdateInfo, TwinStatus } from './types'

type NavTab = 'dashboard' | 'flows' | 'twin' | 'tools'

export default function App() {
  const [tab, setTab] = useState<NavTab>('dashboard')
  const [focusFlowId, setFocusFlowId] = useState<string | null>(null)
  const [twinPageOpened, setTwinPageOpened] = useState(false)

  const navigate = (nextTab: NavTab) => {
    setTab(nextTab)
    if (nextTab === 'twin') setTwinPageOpened(true)
  }

  const [catalog, setCatalog] = useState<CatalogResponse | null>(null)
  const [flows, setFlows] = useState<FlowDoc[]>([])
  const [runs, setRuns] = useState<RunRecord[]>([])
  const [activeRunId, setActiveRunId] = useState<string | null>(null)
  const [liveLogs, setLiveLogs] = useState<string[]>([])
  const [twin, setTwin] = useState<TwinStatus | null>(null)
  const [tools, setTools] = useState<ToolUpdateInfo[]>([])
  const [toolProgress, setToolProgress] = useState<Record<string, ToolJob>>({})

  const [toast, setToast] = useState<{ msg: string; isErr?: boolean } | null>(null)

  const showToast = useCallback((msg: string, isErr = false) => {
    setToast({ msg, isErr })
    setTimeout(() => {
      setToast((cur) => (cur?.msg === msg ? null : cur))
    }, 3200)
  }, [])

  const refreshRuns = useCallback(async () => {
    try {
      const res = await api.listRuns(40)
      setRuns(res.runs)
      setActiveRunId(res.active_run_id)
    } catch {}
  }, [])

  const refreshFlows = useCallback(async () => {
    try {
      setFlows(await api.listFlows())
    } catch {}
  }, [])

  const refreshTwin = useCallback(async () => {
    try {
      setTwin(await api.getTwinStatus())
    } catch {}
  }, [])

  const refreshToolsAndCatalog = useCallback(async () => {
    try {
      const [tRes, cRes] = await Promise.all([api.listTools(), api.getCatalog(false)])
      setTools(tRes.tools)
      setCatalog(cRes)
    } catch {}
  }, [])

  const refreshAll = useCallback(async () => {
    await Promise.all([refreshFlows(), refreshRuns(), refreshTwin(), refreshToolsAndCatalog()])
  }, [refreshFlows, refreshRuns, refreshTwin, refreshToolsAndCatalog])

  useEffect(() => {
    refreshAll()
    const poll = setInterval(() => {
      refreshTwin()
    }, 8000)
    return () => clearInterval(poll)
  }, [refreshAll, refreshTwin])

  // Global real-time event WebSocket
  useEffect(() => {
    let ws: WebSocket | null = null
    let timer: any = null
    let disposed = false

    const connect = () => {
      if (disposed) return
      ws = new WebSocket(wsUrl('/ws/events'))
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg.type === 'run.updated' && msg.data) {
            const rec: RunRecord = msg.data
            setRuns((prev) => {
              const idx = prev.findIndex((r) => r.id === rec.id)
              if (idx >= 0) {
                const copy = [...prev]
                copy[idx] = rec
                return copy
              }
              return [rec, ...prev]
            })
            if (rec.status === 'running') {
              setActiveRunId(rec.id)
            } else {
              setActiveRunId((cur) => (cur === rec.id ? null : cur))
            }
          } else if (msg.type === 'run.log' && msg.data?.line) {
            setLiveLogs((prev) => [...prev.slice(-80), msg.data.line])
          } else if (msg.type === 'twin.status' && msg.data) {
            setTwin(msg.data)
          } else if (msg.type === 'tool.progress' && msg.data) {
            const job: ToolJob = msg.data
            setToolProgress((prev) => ({ ...prev, [job.tool_id]: job }))
          } else if (msg.type === 'tool.updated' || msg.type === 'catalog.updated') {
            refreshToolsAndCatalog()
          }
        } catch {}
      }
      ws.onclose = () => {
        if (!disposed) timer = setTimeout(connect, 2500)
      }
    }

    connect()
    return () => {
      disposed = true
      clearTimeout(timer)
      ws?.close()
    }
  }, [refreshToolsAndCatalog])

  const navItems: { id: NavTab; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'dashboard', label: '总览', icon: <Activity className="h-5 w-5" /> },
    { id: 'flows', label: '编排', icon: <Workflow className="h-5 w-5" /> },
    { id: 'twin', label: '分身', icon: <Monitor className="h-5 w-5" /> },
    {
      id: 'tools',
      label: '工具',
      icon: <Package className="h-5 w-5" />,
      badge: tools.filter((t) => t.update_available).length || undefined,
    },
  ]

  return (
    <div className="flex min-h-screen flex-col bg-surface-950 text-slate-100 md:flex-row">
      {/* Desktop Sidebar */}
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-800/80 bg-surface-900/60 p-4 md:flex">
        <div className="mb-6 px-2">
          <div className="text-base font-bold tracking-tight text-white">多游戏自动化</div>
          <div className="mt-0.5 text-[11px] text-slate-400">异环 · 蓝色星原 · 白银之城 · 桌面分身</div>
        </div>
        <nav className="space-y-1.5">
          {navItems.map((item) => (
            <button
              key={item.id}
              onClick={() => navigate(item.id)}
              className={`flex w-full items-center justify-between rounded-xl px-3.5 py-2.5 text-sm font-medium transition-colors ${
                tab === item.id
                  ? 'bg-indigo-600 text-white shadow'
                  : 'text-slate-300 hover:bg-surface-800'
              }`}
            >
              <span className="flex items-center gap-3">
                {item.icon}
                {item.label}
              </span>
              {item.badge && (
                <span className="rounded-full bg-amber-500 px-1.5 py-0.5 text-[10px] font-bold text-slate-950">
                  {item.badge}
                </span>
              )}
            </button>
          ))}
        </nav>

        <div className="mt-auto rounded-2xl border border-slate-800 bg-surface-950 p-3 text-xs">
          <div className="flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                twin?.state === 'active'
                  ? 'bg-emerald-400'
                  : twin?.state === 'disconnected'
                    ? 'bg-amber-400'
                    : 'bg-slate-600'
              }`}
            />
            <span className="font-medium text-slate-200">
              {twin?.state === 'active'
                ? `分身会话 ${twin.session_id}`
                : twin?.state === 'disconnected'
                  ? `已断连 (${twin.session_id})`
                  : '分身未开启'}
            </span>
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            节点库：{catalog?.nodes.length || 0} 个全量功能节点
          </div>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Mobile Top Header */}
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-800/80 bg-surface-950/90 px-4 py-3 backdrop-blur md:px-6">
          <div className="flex items-center gap-2.5">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                twin?.state === 'active'
                  ? 'bg-emerald-400 shadow-[0_0_8px_#34d399]'
                  : twin?.state === 'disconnected'
                    ? 'bg-amber-400'
                    : 'bg-slate-600'
              }`}
            />
            <h1 className="text-base font-bold text-white">
              {navItems.find((n) => n.id === tab)?.label}
              <span className="ml-2 text-xs font-normal text-slate-400 md:hidden">
                {twin?.state === 'active' ? `分身 ${twin.session_id}` : twin?.state === 'disconnected' ? '已断连' : '未开启'}
              </span>
            </h1>
          </div>

          <div className="flex items-center gap-2">
            {activeRunId && (
              <button
                onClick={() => api.stopRun().then((r) => showToast(r.message))}
                className="flex items-center gap-1.5 rounded-xl bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white shadow"
              >
                <Square className="h-3 w-3 fill-current" />
                停止任务
              </button>
            )}
            <form action="/logout" method="post">
              <button
                type="submit"
                aria-label="退出登录"
                title="退出登录"
                className="flex items-center gap-1.5 rounded-xl border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-300 hover:text-white"
              >
                <LogOut className="h-4 w-4" />
                <span className="hidden sm:inline">退出登录</span>
              </button>
            </form>
          </div>
        </header>

        {/* Page Content */}
        <main className="mx-auto w-full max-w-5xl flex-1 p-4 pb-24 md:p-6 md:pb-8">
          {tab === 'dashboard' && (
            <DashboardPage
              flows={flows}
              runs={runs}
              activeRunId={activeRunId}
              liveLogs={liveLogs}
              twin={twin}
              onRefresh={refreshRuns}
              onGoFlows={(fid) => {
                setFocusFlowId(fid)
                navigate('flows')
              }}
              onGoTwin={() => navigate('twin')}
              onToast={showToast}
            />
          )}
          {tab === 'flows' && (
            <FlowsPage
              flows={flows}
              initialFlowId={focusFlowId}
              catalog={catalog}
              activeRunId={activeRunId}
              onFlowsChanged={refreshFlows}
              onRunStarted={() => {
                setLiveLogs([])
                refreshRuns()
                navigate('dashboard')
              }}
              onToast={showToast}
            />
          )}
          {twinPageOpened && (
            <div hidden={tab !== 'twin'}>
              <TwinPage twin={twin} onRefreshTwin={refreshTwin} onToast={showToast} />
            </div>
          )}
          {tab === 'tools' && (
            <ToolsPage
              tools={tools}
              toolProgress={toolProgress}
              twin={twin}
              onRefreshAll={refreshAll}
              onToast={showToast}
            />
          )}
        </main>
      </div>

      {/* Mobile Bottom Navigation */}
      <nav className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-4 border-t border-slate-800 bg-surface-900/95 px-2 pt-2 pb-safe backdrop-blur md:hidden">
        {navItems.map((item) => {
          const active = tab === item.id
          return (
            <button
              key={item.id}
              onClick={() => navigate(item.id)}
              className={`relative flex flex-col items-center gap-1 rounded-xl py-1 text-[11px] font-medium transition-colors ${
                active ? 'text-indigo-400' : 'text-slate-400'
              }`}
            >
              {item.icon}
              <span>{item.label}</span>
              {item.badge && (
                <span className="absolute right-4 top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-500 px-1 text-[9px] font-bold text-slate-950">
                  {item.badge}
                </span>
              )}
            </button>
          )
        })}
      </nav>

      {/* Toast */}
      {toast && (
        <div
          className={`fixed left-1/2 top-16 z-50 -translate-x-1/2 rounded-xl border px-4 py-2.5 text-xs font-medium shadow-2xl ${
            toast.isErr
              ? 'border-rose-500/50 bg-rose-950/95 text-rose-100'
              : 'border-indigo-500/50 bg-surface-800/95 text-white'
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  )
}
