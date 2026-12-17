import React, { useEffect, useState } from 'react'
import {
  CheckCircle2,
  Download,
  ExternalLink,
  KeyRound,
  RefreshCw,
  Save,
  Settings2,
  Sparkles,
} from 'lucide-react'
import { api } from '../api'
import type { PlatformSettings, ToolJob, ToolUpdateInfo, TwinStatus } from '../types'

interface Props {
  tools: ToolUpdateInfo[]
  toolProgress: Record<string, ToolJob>
  twin: TwinStatus | null
  onRefreshAll: () => Promise<void>
  onToast: (msg: string, isErr?: boolean) => void
}

export const ToolsPage: React.FC<Props> = ({ tools, toolProgress, twin, onRefreshAll, onToast }) => {
  const [checkingId, setCheckingId] = useState<string | null>(null)
  const [refreshingCatId, setRefreshingCatId] = useState<string | null>(null)
  const [settings, setSettings] = useState<PlatformSettings | null>(null)
  const [savingSettings, setSavingSettings] = useState(false)

  const [credAccount, setCredAccount] = useState('')
  const [credPassword, setCredPassword] = useState('')
  const [savingCred, setSavingCred] = useState(false)

  useEffect(() => {
    api.getSettings().then(setSettings).catch(() => {})
  }, [])

  useEffect(() => {
    if (twin?.saved_account && !credAccount) {
      setCredAccount(twin.saved_account)
    }
  }, [twin?.saved_account])

  const handleCheckUpdate = async (toolId: string) => {
    setCheckingId(toolId)
    try {
      const info = await api.checkToolUpdate(toolId)
      await onRefreshAll()
      onToast(
        info.update_available
          ? `发现新版本 ${info.latest_version}！`
          : `${info.name} 已是最新 (${info.current_version})`
      )
    } catch (err: any) {
      onToast(err.message || '检查更新失败', true)
    } finally {
      setCheckingId(null)
    }
  }

  const handleUpgrade = async (tool: ToolUpdateInfo) => {
    try {
      await api.upgradeTool(tool.id, tool.latest_version || undefined)
      onToast(`已开始原地更新 ${tool.name}，请稍候...`)
    } catch (err: any) {
      onToast(err.message || '启动更新失败', true)
    }
  }

  const handleRefreshCatalog = async (toolId: string) => {
    setRefreshingCatId(toolId)
    try {
      await api.refreshCatalog(toolId)
      await onRefreshAll()
      onToast('已重新扫描全部功能节点与配置项')
    } catch (err: any) {
      onToast(err.message || '刷新失败', true)
    } finally {
      setRefreshingCatId(null)
    }
  }

  const handleSaveSettings = async () => {
    if (!settings) return
    setSavingSettings(true)
    try {
      const next = await api.updateSettings(settings)
      setSettings(next)
      onToast('系统设置已保存')
    } catch (err: any) {
      onToast(err.message || '保存失败', true)
    } finally {
      setSavingSettings(false)
    }
  }

  const handleSaveCred = async () => {
    if (!credPassword) {
      onToast('请输入 Windows 登录密码', true)
      return
    }
    setSavingCred(true)
    try {
      await api.saveTwinCredentials(credAccount, credPassword)
      setCredPassword('')
      await onRefreshAll()
      onToast('已使用 Windows DPAPI 加密保存分身登录凭据')
    } catch (err: any) {
      onToast(err.message || '保存凭据失败', true)
    } finally {
      setSavingCred(false)
    }
  }

  return (
    <div className="space-y-5">
      {/* Tool Management Cards */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-200">自动化工具下载与原地升级</h2>
          <span className="text-[11px] text-slate-500">固定目录升级 · 自动保留配置与自定义脚本</span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {tools.map((tool) => {
            const job = toolProgress[tool.id] || tool.active_job
            const running = job?.status === 'running'
            return (
              <div key={tool.id} className="rounded-2xl border border-slate-800 bg-surface-900 p-4 space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-base font-semibold text-white">{tool.name}</h3>
                      {tool.update_available ? (
                        <span className="rounded-md bg-amber-500/20 px-2 py-0.5 text-[10px] font-semibold text-amber-300">
                          可升级至 {tool.latest_version}
                        </span>
                      ) : tool.installed ? (
                        <span className="flex items-center gap-1 rounded-md bg-emerald-500/15 px-2 py-0.5 text-[10px] text-emerald-300">
                          <CheckCircle2 className="h-3 w-3" /> 已安装
                        </span>
                      ) : (
                        <span className="rounded-md bg-rose-500/20 px-2 py-0.5 text-[10px] text-rose-300">
                          未安装
                        </span>
                      )}
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-slate-400">
                      当前：{tool.current_version}
                      {tool.latest_version ? ` · 最新：${tool.latest_version}` : ''}
                    </div>
                    <div className="mt-0.5 truncate font-mono text-[10px] text-slate-500">
                      {tool.install_dir}
                    </div>
                  </div>
                  <a
                    href={tool.release_url}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-lg bg-slate-800 p-2 text-slate-400 hover:text-white"
                    title="打开发布页"
                  >
                    <ExternalLink className="h-4 w-4" />
                  </a>
                </div>

                {/* Live Upgrade Progress */}
                {job && (
                  <div className="rounded-xl border border-slate-800 bg-surface-950 p-3 space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-slate-200">{job.message}</span>
                      <span className="font-mono text-indigo-300">{Math.round(job.progress)}%</span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        style={{ width: `${Math.min(100, Math.max(0, job.progress))}%` }}
                        className={`h-full transition-all duration-300 ${
                          job.status === 'failed'
                            ? 'bg-rose-500'
                            : job.status === 'completed'
                              ? 'bg-emerald-500'
                              : 'bg-indigo-500'
                        }`}
                      />
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap gap-2">
                  <button
                    disabled={checkingId === tool.id || running}
                    onClick={() => handleCheckUpdate(tool.id)}
                    className="flex items-center gap-1.5 rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-40"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${checkingId === tool.id ? 'animate-spin' : ''}`} />
                    检查更新
                  </button>

                  <button
                    disabled={running}
                    onClick={() => handleUpgrade(tool)}
                    className={`flex flex-1 items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold text-white disabled:opacity-40 ${
                      tool.update_available || !tool.installed
                        ? 'bg-indigo-600 hover:bg-indigo-500'
                        : 'bg-slate-700 hover:bg-slate-600'
                    }`}
                  >
                    <Download className="h-3.5 w-3.5" />
                    {running
                      ? '更新中...'
                      : !tool.installed
                        ? '一键下载安装'
                        : tool.update_available
                          ? `原地升级到 ${tool.latest_version}`
                          : '重新下载/修复'}
                  </button>

                  <button
                    disabled={refreshingCatId === tool.id}
                    onClick={() => handleRefreshCatalog(tool.id)}
                    className="flex items-center gap-1 rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-xs text-slate-300 hover:bg-slate-800"
                    title="重新扫描全部功能节点"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    扫节点
                  </button>
                </div>

                {tool.release_notes && (
                  <details className="rounded-xl border border-slate-800/80 bg-surface-950/60 px-3 py-2">
                    <summary className="cursor-pointer text-xs text-slate-400">查看最新版本更新说明</summary>
                    <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap font-sans text-[11px] leading-relaxed text-slate-300">
                      {tool.release_notes}
                    </pre>
                  </details>
                )}
              </div>
            )
          })}
        </div>
      </section>

      {/* Platform Settings */}
      {settings && (
        <section className="rounded-2xl border border-slate-800 bg-surface-900 p-4 space-y-3.5">
          <div className="flex items-center gap-2">
            <Settings2 className="h-4 w-4 text-indigo-400" />
            <h2 className="text-sm font-semibold text-white">全局设置（代理 / 客户端路径 / 通知）</h2>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <label className="text-xs text-slate-400">更新下载网络代理模式</label>
              <select
                value={settings.proxy_mode}
                onChange={(e) => setSettings({ ...settings, proxy_mode: e.target.value as any })}
                className="w-full rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white"
              >
                <option value="system">自动跟随 Windows 系统代理</option>
                <option value="custom">自定义代理地址</option>
                <option value="direct">直连（不走代理）</option>
              </select>
            </div>

            <div className="space-y-1">
              <label className="text-xs text-slate-400">代理地址（如 http://127.0.0.1:7890）</label>
              <input
                value={settings.proxy_url}
                onChange={(e) => setSettings({ ...settings, proxy_url: e.target.value })}
                className="w-full rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white"
              />
            </div>

            <div className="space-y-1 sm:col-span-2">
              <label className="text-xs text-slate-400">蓝色星原客户端路径 (AzurPromilia.exe)</label>
              <input
                value={settings.ap_exe_path}
                onChange={(e) => setSettings({ ...settings, ap_exe_path: e.target.value })}
                className="w-full rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 font-mono text-xs text-white"
              />
            </div>

            <div className="space-y-1 sm:col-span-2">
              <label className="text-xs text-slate-400">
                白银之城游戏路径 (SilverPalaceClient-Win64-Shipping.exe 或游戏根目录，留空自动查找)
              </label>
              <input
                value={settings.sp_game_path}
                onChange={(e) => setSettings({ ...settings, sp_game_path: e.target.value })}
                placeholder="例如 D:\Games\Silver Palace\SilverPalace\Binaries\Win64\SilverPalaceClient-Win64-Shipping.exe"
                className="w-full rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 font-mono text-xs text-white"
              />
            </div>

            <div className="space-y-1 sm:col-span-2">
              <label className="text-xs text-slate-400">钉钉群机器人 Webhook（可选，Flow 完成自动推送）</label>
              <input
                value={settings.dingtalk_webhook}
                onChange={(e) => setSettings({ ...settings, dingtalk_webhook: e.target.value })}
                placeholder="https://oapi.dingtalk.com/robot/send?access_token=..."
                className="w-full rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-xs text-white"
              />
            </div>
          </div>

          <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-surface-950 p-3">
            <div>
              <div className="text-xs font-medium text-white">运行 Flow 时自动开启/重连分身</div>
              <div className="text-[11px] text-slate-400">分身未连接时自动通过私有桌面静默启动</div>
            </div>
            <button
              type="button"
              onClick={() => setSettings({ ...settings, auto_start_twin_on_run: !settings.auto_start_twin_on_run })}
              className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
                settings.auto_start_twin_on_run ? 'bg-indigo-500' : 'bg-slate-700'
              }`}
            >
              <span
                className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                  settings.auto_start_twin_on_run ? 'translate-x-6' : 'translate-x-1'
                }`}
              />
            </button>
          </div>

          <button
            disabled={savingSettings}
            onClick={handleSaveSettings}
            className="flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Save className="h-3.5 w-3.5" />
            {savingSettings ? '保存中...' : '保存全局设置'}
          </button>
        </section>
      )}

      {/* Windows DPAPI Credential Management */}
      <section className="rounded-2xl border border-slate-800 bg-surface-900 p-4 space-y-3">
        <div className="flex items-center gap-2">
          <KeyRound className="h-4 w-4 text-emerald-400" />
          <h2 className="text-sm font-semibold text-white">桌面分身自动登录凭据 (Windows DPAPI)</h2>
        </div>
        <p className="text-xs text-slate-400">
          当前已保存账号：<span className="font-mono text-slate-200">{twin?.saved_account || '未保存'}</span>
        </p>
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          <input
            value={credAccount}
            onChange={(e) => setCredAccount(e.target.value)}
            placeholder="Windows 账号（留空自动识别）"
            className="rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-xs text-white"
          />
          <input
            type="password"
            value={credPassword}
            onChange={(e) => setCredPassword(e.target.value)}
            placeholder="输入新密码以更新凭据"
            className="rounded-xl border border-slate-700 bg-surface-950 px-3 py-2 text-xs text-white"
          />
        </div>
        <div className="flex gap-2">
          <button
            disabled={savingCred}
            onClick={handleSaveCred}
            className="rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500"
          >
            {savingCred ? '加密保存中...' : '更新登录凭据'}
          </button>
          {twin?.saved_account && (
            <button
              onClick={async () => {
                if (!window.confirm('确定清除已保存的分身登录凭据吗？')) return
                await api.clearTwinCredentials()
                await onRefreshAll()
                onToast('已清除分身凭据')
              }}
              className="rounded-xl border border-rose-500/40 bg-rose-950/20 px-3.5 py-2 text-xs text-rose-300"
            >
              清除凭据
            </button>
          )}
        </div>
      </section>
    </div>
  )
}
