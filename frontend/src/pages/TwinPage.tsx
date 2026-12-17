import React, { useEffect, useRef, useState } from 'react'
import {
  Camera,
  Crosshair,
  Eye,
  Hand,
  Keyboard,
  Maximize2,
  Minimize2,
  MousePointerClick,
  Power,
  PowerOff,
  RefreshCw,
  Send,
  Unplug,
} from 'lucide-react'
import { api, wsUrl } from '../api'
import type { TwinStatus } from '../types'

interface Props {
  twin: TwinStatus | null
  onRefreshTwin: () => Promise<void>
  onToast: (msg: string, isErr?: boolean) => void
}

const HOTKEYS: { label: string; payload: Record<string, any> }[] = [
  { label: 'ESC', payload: { type: 'key_press', key: 'ESC' } },
  { label: 'Enter', payload: { type: 'key_press', key: 'ENTER' } },
  { label: 'Space', payload: { type: 'key_press', key: 'SPACE' } },
  { label: 'F1', payload: { type: 'key_press', key: 'F1' } },
  { label: 'F2', payload: { type: 'key_press', key: 'F2' } },
  { label: 'F5', payload: { type: 'key_press', key: 'F5' } },
  { label: 'Win', payload: { type: 'key_press', key: 'WIN' } },
  { label: 'Alt+Enter', payload: { type: 'hotkey', keys: ['ALT', 'ENTER'] } },
  { label: 'Alt+F4', payload: { type: 'hotkey', keys: ['ALT', 'F4'] } },
  { label: '滚轮↑', payload: { type: 'wheel', delta: 240 } },
  { label: '滚轮↓', payload: { type: 'wheel', delta: -240 } },
]

export const TwinPage: React.FC<Props> = ({ twin, onRefreshTwin, onToast }) => {
  const [busyAction, setBusyAction] = useState<string | null>(null)
  const [previewOn, setPreviewOn] = useState(true)
  const [quality, setQuality] = useState<'eco' | 'balanced' | 'hd'>('balanced')
  const [controlEnabled, setControlEnabled] = useState(false)
  const [touchMode, setTouchMode] = useState<'direct' | 'trackpad'>('direct')
  const [mouseBtn, setMouseBtn] = useState<'left' | 'right'>('left')
  const [fullscreen, setFullscreen] = useState(false)
  const [streamConnected, setStreamConnected] = useState(false)
  const [fps, setFps] = useState(0)
  const [resolution, setResolution] = useState('1920×1080')
  const [showKeyboard, setShowKeyboard] = useState(false)
  const [textToSend, setTextToSend] = useState('')

  // Virtual cursor position (normalized 0..1) for trackpad mode
  const [cursor, setCursor] = useState({ x: 0.5, y: 0.5 })
  const trackpadRef = useRef<{ lastX: number; lastY: number; moved: boolean } | null>(null)

  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const inputWsRef = useRef<WebSocket | null>(null)
  const frameCountRef = useRef(0)

  const isActive = twin?.state === 'active'
  const sessionId = twin?.session_id

  // FPS counter
  useEffect(() => {
    const id = setInterval(() => {
      setFps(frameCountRef.current)
      frameCountRef.current = 0
    }, 1000)
    return () => clearInterval(id)
  }, [])

  // Stream WebSocket lifecycle
  useEffect(() => {
    setStreamConnected(false)
    if (!isActive || !previewOn) return

    let disposed = false
    let socket: WebSocket | null = null
    let retryTimer: ReturnType<typeof setTimeout> | undefined

    const connect = () => {
      const ws = new WebSocket(wsUrl(`/ws/twin/stream?quality=${quality}`))
      ws.binaryType = 'arraybuffer'
      socket = ws

      const drawFrame = (image: ImageBitmap | HTMLImageElement) => {
        const canvas = canvasRef.current
        if (disposed || ws.readyState !== WebSocket.OPEN || !canvas) return
        if (canvas.width !== image.width || canvas.height !== image.height) {
          canvas.width = image.width
          canvas.height = image.height
        }
        canvas.getContext('2d')?.drawImage(image, 0, 0)
        frameCountRef.current += 1
      }

      ws.onopen = () => {
        if (!disposed) setStreamConnected(true)
      }
      ws.onclose = () => {
        if (disposed) return
        setStreamConnected(false)
        retryTimer = setTimeout(connect, 2500)
      }
      ws.onmessage = async (event) => {
        if (disposed || !(event.data instanceof ArrayBuffer) || event.data.byteLength <= 8) return
        const view = new DataView(event.data)
        const origW = view.getUint16(0, false)
        const origH = view.getUint16(2, false)
        if (origW && origH) setResolution(`${origW}×${origH}`)

        const blob = new Blob([event.data.slice(8)], { type: 'image/jpeg' })
        try {
          const bitmap = await createImageBitmap(blob)
          drawFrame(bitmap)
          bitmap.close()
        } catch {
          if (disposed || ws.readyState !== WebSocket.OPEN) return
          const url = URL.createObjectURL(blob)
          const img = new Image()
          img.onload = () => {
            URL.revokeObjectURL(url)
            drawFrame(img)
          }
          img.onerror = () => URL.revokeObjectURL(url)
          img.src = url
        }
      }
    }

    connect()
    return () => {
      disposed = true
      clearTimeout(retryTimer)
      socket?.close()
    }
  }, [isActive, sessionId, previewOn, quality])

  // Input WebSocket lifecycle
  useEffect(() => {
    if (!isActive || !controlEnabled) {
      inputWsRef.current?.close()
      inputWsRef.current = null
      return
    }
    const ws = new WebSocket(wsUrl('/ws/twin/input'))
    inputWsRef.current = ws
    return () => {
      ws.close()
    }
  }, [isActive, controlEnabled])

  const sendInput = (ev: Record<string, any>) => {
    const ws = inputWsRef.current
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(ev))
    } else {
      api.sendTwinInput(ev).catch(() => {})
    }
  }

  const runAction = async (label: string, fn: () => Promise<any>) => {
    setBusyAction(label)
    try {
      await fn()
      await onRefreshTwin()
      onToast(`${label}完成`)
    } catch (err: any) {
      onToast(err.message || `${label}失败`, true)
    } finally {
      setBusyAction(null)
    }
  }

  const normCoords = (clientX: number, clientY: number) => {
    const canvas = canvasRef.current
    if (!canvas) return null
    const rect = canvas.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return null
    return {
      x: Math.max(0, Math.min(1, (clientX - rect.left) / rect.width)),
      y: Math.max(0, Math.min(1, (clientY - rect.top) / rect.height)),
    }
  }

  const handleCanvasPointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!controlEnabled) return
    e.preventDefault()
    if (touchMode === 'trackpad') {
      trackpadRef.current = { lastX: e.clientX, lastY: e.clientY, moved: false }
      return
    }
    const pos = normCoords(e.clientX, e.clientY)
    if (!pos) return
    setCursor(pos)
    const btn = e.button === 2 ? 'right' : mouseBtn
    sendInput({ type: 'click', x: pos.x, y: pos.y, button: btn })
  }

  const handleCanvasPointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!controlEnabled || touchMode !== 'trackpad' || !trackpadRef.current) return
    e.preventDefault()
    const canvas = canvasRef.current
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    const dx = (e.clientX - trackpadRef.current.lastX) / Math.max(1, rect.width)
    const dy = (e.clientY - trackpadRef.current.lastY) / Math.max(1, rect.height)
    if (Math.abs(dx) > 0.002 || Math.abs(dy) > 0.002) {
      trackpadRef.current.moved = true
    }
    trackpadRef.current.lastX = e.clientX
    trackpadRef.current.lastY = e.clientY
    setCursor((prev) => {
      const nx = Math.max(0, Math.min(1, prev.x + dx * 1.4))
      const ny = Math.max(0, Math.min(1, prev.y + dy * 1.4))
      sendInput({ type: 'move', x: nx, y: ny })
      return { x: nx, y: ny }
    })
  }

  const handleCanvasPointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!controlEnabled || touchMode !== 'trackpad' || !trackpadRef.current) return
    e.preventDefault()
    const wasTap = !trackpadRef.current.moved
    trackpadRef.current = null
    if (wasTap) {
      sendInput({ type: 'click', x: cursor.x, y: cursor.y, button: mouseBtn })
    }
  }

  const handleSendText = () => {
    if (!textToSend) return
    sendInput({ type: 'text', text: textToSend })
    setTextToSend('')
    onToast('已发送文本到分身')
  }

  return (
    <div className="space-y-4">
      {/* Status & Lifecycle Controls */}
      <div className="rounded-2xl border border-slate-800 bg-surface-900 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <span
              className={`h-3 w-3 rounded-full ${
                twin?.state === 'active'
                  ? 'bg-emerald-400 shadow-[0_0_10px_#34d399]'
                  : twin?.state === 'disconnected'
                    ? 'bg-amber-400'
                    : 'bg-slate-600'
              }`}
            />
            <div>
              <div className="text-sm font-semibold text-white">
                {twin?.state === 'active'
                  ? `分身运行中 · 会话 ${twin.session_id}`
                  : twin?.state === 'disconnected'
                    ? `分身已断连（进程保留）· 会话 ${twin.session_id}`
                    : '分身已关闭'}
              </div>
              <div className="text-[11px] text-slate-400">
                {twin?.state === 'active'
                  ? `前台：${twin.foreground_process || '桌面'} · 分辨率 ${resolution}`
                  : twin?.saved_account
                    ? `自动登录凭据：${twin.saved_account}`
                    : '未保存自动登录凭据（可在工具页设置）'}
              </div>
            </div>
          </div>

          <button
            onClick={() => onRefreshTwin()}
            className="rounded-xl bg-slate-800 p-2 text-slate-300 hover:bg-slate-700"
            title="刷新状态"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
        </div>

        {/* 4 Core Lifecycle Buttons */}
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <button
            disabled={!!busyAction || twin?.state === 'active'}
            onClick={() => runAction('开启分身', () => api.startTwin())}
            className="flex items-center justify-center gap-1.5 rounded-xl bg-emerald-600 py-2.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-35"
          >
            <Power className="h-4 w-4" />
            {busyAction === '开启分身' ? '开启中...' : '开启分身'}
          </button>

          <button
            disabled={!!busyAction || twin?.state !== 'disconnected'}
            onClick={() => runAction('重连分身', () => api.reconnectTwin())}
            className="flex items-center justify-center gap-1.5 rounded-xl bg-indigo-600 py-2.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-35"
          >
            <RefreshCw className="h-4 w-4" />
            {busyAction === '重连分身' ? '重连中...' : '重连分身'}
          </button>

          <button
            disabled={!!busyAction || twin?.state !== 'active'}
            onClick={() => runAction('断连分身', () => api.disconnectTwin())}
            className="flex items-center justify-center gap-1.5 rounded-xl border border-amber-500/40 bg-amber-500/15 py-2.5 text-xs font-semibold text-amber-200 hover:bg-amber-500/25 disabled:opacity-35"
          >
            <Unplug className="h-4 w-4" />
            {busyAction === '断连分身' ? '断连中...' : '断连分身'}
          </button>

          <button
            disabled={!!busyAction || twin?.state === 'closed'}
            onClick={() => {
              if (!window.confirm('彻底结束分身会注销子会话并关闭其中所有游戏，确定继续吗？')) return
              runAction('结束分身', () => api.stopTwin())
            }}
            className="flex items-center justify-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/15 py-2.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/25 disabled:opacity-35"
          >
            <PowerOff className="h-4 w-4" />
            {busyAction === '结束分身' ? '结束中...' : '结束分身'}
          </button>
        </div>

        {twin?.running_games && twin.running_games.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            {twin.running_games.map((g) => (
              <span
                key={g.pid}
                className="rounded-lg border border-indigo-500/30 bg-indigo-950/40 px-2.5 py-1 text-xs text-indigo-200"
              >
                🎮 {g.name} (PID {g.pid})
              </span>
            ))}
            <button
              onClick={() => runAction('激活游戏焦点', () => api.focusTwinGame())}
              className="ml-auto flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700"
            >
              <Crosshair className="h-3.5 w-3.5" />
              切游戏到前台
            </button>
          </div>
        )}
      </div>

      {/* Live Preview & Remote Control Area */}
      <div
        className={
          fullscreen
            ? 'fixed inset-0 z-50 flex flex-col bg-black p-2'
            : 'overflow-hidden rounded-2xl border border-slate-800 bg-surface-900'
        }
      >
        {/* Preview Toolbar */}
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-800 bg-surface-950/90 px-3 py-2.5">
          <button
            onClick={() => setControlEnabled((v) => !v)}
            disabled={!isActive}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition-colors disabled:opacity-40 ${
              controlEnabled
                ? 'bg-emerald-600 text-white shadow'
                : 'border border-slate-700 bg-surface-900 text-slate-300'
            }`}
          >
            {controlEnabled ? <Hand className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
            {controlEnabled ? '操控已开启' : '只看模式'}
          </button>

          {controlEnabled && (
            <>
              <button
                onClick={() => setTouchMode((m) => (m === 'direct' ? 'trackpad' : 'direct'))}
                className="flex items-center gap-1 rounded-xl border border-slate-700 bg-surface-900 px-2.5 py-1.5 text-xs text-slate-200"
              >
                <MousePointerClick className="h-3.5 w-3.5" />
                {touchMode === 'direct' ? '直点' : '触控板'}
              </button>
              <button
                onClick={() => setMouseBtn((b) => (b === 'left' ? 'right' : 'left'))}
                className={`rounded-xl border px-2.5 py-1.5 text-xs font-medium ${
                  mouseBtn === 'right'
                    ? 'border-amber-400 bg-amber-500/20 text-amber-200'
                    : 'border-slate-700 bg-surface-900 text-slate-300'
                }`}
              >
                {mouseBtn === 'left' ? '左键' : '右键'}
              </button>
            </>
          )}

          <select
            value={quality}
            onChange={(e) => setQuality(e.target.value as any)}
            className="rounded-xl border border-slate-700 bg-surface-900 px-2 py-1.5 text-xs text-slate-200"
          >
            <option value="eco">省流 (540p)</option>
            <option value="balanced">均衡 (720p)</option>
            <option value="hd">清晰 (1080p)</option>
          </select>

          <button
            onClick={() => setShowKeyboard((v) => !v)}
            disabled={!isActive}
            className={`rounded-xl border p-1.5 disabled:opacity-40 ${
              showKeyboard
                ? 'border-indigo-400 bg-indigo-500/20 text-indigo-200'
                : 'border-slate-700 bg-surface-900 text-slate-300'
            }`}
            title="虚拟键盘与快捷键"
          >
            <Keyboard className="h-4 w-4" />
          </button>

          <a
            href="/api/v1/twin/screenshot?width=1920&quality=90"
            target="_blank"
            rel="noreferrer"
            className="rounded-xl border border-slate-700 bg-surface-900 p-1.5 text-slate-300 hover:text-white"
            title="下载高清原图"
          >
            <Camera className="h-4 w-4" />
          </a>

          <button
            onClick={() => setPreviewOn((v) => !v)}
            className="ml-auto rounded-xl border border-slate-700 bg-surface-900 px-2.5 py-1.5 text-xs text-slate-300"
          >
            {previewOn ? `${fps} FPS` : '已暂停预览'}
          </button>

          <button
            onClick={() => setFullscreen((v) => !v)}
            className="rounded-xl border border-slate-700 bg-surface-900 p-1.5 text-slate-300 hover:text-white"
            title="全屏切换"
          >
            {fullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
          </button>
        </div>

        {/* Canvas Viewport */}
        <div
          className={`relative flex items-center justify-center bg-black ${
            fullscreen ? 'flex-1 overflow-hidden' : 'aspect-video w-full'
          }`}
        >
          {isActive && previewOn ? (
            <>
              <canvas
                ref={canvasRef}
                onPointerDown={handleCanvasPointerDown}
                onPointerMove={handleCanvasPointerMove}
                onPointerUp={handleCanvasPointerUp}
                onContextMenu={(e) => {
                  e.preventDefault()
                  if (!controlEnabled) return
                  const pos = normCoords(e.clientX, e.clientY)
                  if (pos) sendInput({ type: 'right_click', x: pos.x, y: pos.y })
                }}
                className={`max-h-full max-w-full object-contain ${
                  controlEnabled ? 'touch-none cursor-crosshair' : 'cursor-default'
                }`}
              />
              {controlEnabled && touchMode === 'trackpad' && (
                <div
                  style={{ left: `${cursor.x * 100}%`, top: `${cursor.y * 100}%` }}
                  className="pointer-events-none absolute h-4 w-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-emerald-400 bg-emerald-400/30 shadow"
                />
              )}
              {!streamConnected && (
                <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/50 text-xs text-slate-300">
                  正在建立分身实时画面流...
                </div>
              )}
            </>
          ) : (
            <div className="p-6 text-center text-sm text-slate-500">
              {!isActive
                ? '分身未连接，点击上方「开启分身」或「重连分身」即可实时预览与操控'
                : '预览已暂停（节省流量与 CPU）'}
            </div>
          )}
        </div>

        {/* Virtual Hotkeys & Text Input Drawer */}
        {showKeyboard && isActive && (
          <div className="space-y-2.5 border-t border-slate-800 bg-surface-950 p-3">
            <div className="flex gap-1.5 overflow-x-auto pb-1">
              {HOTKEYS.map((hk) => (
                <button
                  key={hk.label}
                  onClick={() => sendInput(hk.payload)}
                  className="shrink-0 rounded-lg border border-slate-700 bg-surface-900 px-3 py-1.5 text-xs font-medium text-slate-200 active:bg-indigo-600"
                >
                  {hk.label}
                </button>
              ))}
            </div>
            <div className="flex gap-2">
              <input
                value={textToSend}
                onChange={(e) => setTextToSend(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSendText()}
                placeholder="输入要发送到分身窗口的文字（支持中文）..."
                className="flex-1 rounded-xl border border-slate-700 bg-surface-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              />
              <button
                onClick={handleSendText}
                className="flex items-center gap-1 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white"
              >
                <Send className="h-3.5 w-3.5" />
                发送
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
