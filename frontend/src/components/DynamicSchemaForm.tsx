import React, { useMemo } from 'react'
import type { ConfigFieldSchema } from '../types'

interface Props {
  fields: ConfigFieldSchema[]
  values: Record<string, any>
  overrides: Record<string, any>
  onChange: (key: string, val: any) => void
}

export const DynamicSchemaForm: React.FC<Props> = ({ fields, values, overrides, onChange }) => {
  // Compute conditional visibility based on `sub_configs`
  const hiddenKeys = useMemo(() => {
    const controlled = new Set<string>()
    const visible = new Set<string>()
    for (const f of fields) {
      if (!f.sub_configs) continue
      const currentVal = String(values[f.key] ?? f.default ?? '')
      for (const [opt, childKeys] of Object.entries(f.sub_configs)) {
        for (const ck of childKeys) {
          controlled.add(ck)
          if (opt === currentVal) visible.add(ck)
        }
      }
    }
    const hidden = new Set<string>()
    for (const ck of controlled) {
      if (!visible.has(ck)) hidden.add(ck)
    }
    return hidden
  }, [fields, values])

  if (!fields.length) {
    return (
      <div className="rounded-xl border border-slate-800 bg-surface-900/60 p-4 text-center text-sm text-slate-400">
        此节点没有额外可调配置项，可直接运行。
      </div>
    )
  }

  return (
    <div className="space-y-3">
      {fields.map((field) => {
        if (hiddenKeys.has(field.key)) return null
        const val = values[field.key] !== undefined ? values[field.key] : field.default
        const isOverridden = Object.prototype.hasOwnProperty.call(overrides, field.key)

        return (
          <div
            key={field.key}
            className={`rounded-xl border p-3.5 transition-colors ${
              isOverridden
                ? 'border-indigo-500/50 bg-indigo-950/20'
                : 'border-slate-800/90 bg-surface-900/80'
            }`}
          >
            {field.field_type === 'boolean' ? (
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-slate-100">{field.label}</span>
                    {isOverridden && (
                      <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300">
                        已覆写
                      </span>
                    )}
                  </div>
                  {field.description && (
                    <p className="mt-0.5 text-xs text-slate-400 leading-relaxed">{field.description}</p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => onChange(field.key, !val)}
                  className={`relative inline-flex h-7 w-12 shrink-0 items-center rounded-full transition-colors ${
                    val ? 'bg-indigo-500' : 'bg-slate-700'
                  }`}
                >
                  <span
                    className={`inline-block h-5 w-5 transform rounded-full bg-white shadow transition-transform ${
                      val ? 'translate-x-6' : 'translate-x-1'
                    }`}
                  />
                </button>
              </div>
            ) : (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <label className="text-sm font-medium text-slate-100">{field.label}</label>
                  {isOverridden && (
                    <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300">
                      已覆写
                    </span>
                  )}
                </div>
                {field.description && (
                  <p className="text-xs text-slate-400 leading-relaxed">{field.description}</p>
                )}

                {field.field_type === 'select' && field.options ? (
                  <select
                    value={String(val ?? '')}
                    onChange={(e) => onChange(field.key, e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2.5 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                  >
                    {field.options.map((opt) => (
                      <option key={String(opt)} value={String(opt)}>
                        {String(opt)}
                      </option>
                    ))}
                  </select>
                ) : field.field_type === 'multi_select' && field.options ? (
                  <div className="flex flex-wrap gap-2 pt-1">
                    {field.options.map((opt) => {
                      const arr: any[] = Array.isArray(val) ? val : []
                      const selected = arr.includes(opt)
                      return (
                        <button
                          key={String(opt)}
                          type="button"
                          onClick={() => {
                            const next = selected ? arr.filter((x) => x !== opt) : [...arr, opt]
                            onChange(field.key, next)
                          }}
                          className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                            selected
                              ? 'border-indigo-400 bg-indigo-500/25 text-indigo-200'
                              : 'border-slate-700 bg-surface-950 text-slate-400 hover:border-slate-600'
                          }`}
                        >
                          {String(opt)}
                        </button>
                      )
                    })}
                  </div>
                ) : field.field_type === 'integer' || field.field_type === 'number' ? (
                  <input
                    type="number"
                    step={field.field_type === 'integer' ? 1 : 'any'}
                    min={field.min}
                    max={field.max}
                    value={val ?? ''}
                    onChange={(e) => {
                      const raw = e.target.value
                      if (raw === '') return
                      onChange(field.key, field.field_type === 'integer' ? parseInt(raw, 10) : parseFloat(raw))
                    }}
                    className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                  />
                ) : field.field_type === 'text' ? (
                  <textarea
                    rows={3}
                    value={String(val ?? '')}
                    onChange={(e) => onChange(field.key, e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                  />
                ) : field.field_type === 'list' || field.field_type === 'json' ? (
                  <textarea
                    rows={3}
                    value={typeof val === 'string' ? val : JSON.stringify(val, null, 2)}
                    onChange={(e) => {
                      try {
                        onChange(field.key, JSON.parse(e.target.value))
                      } catch {
                        // Allow intermediate editing via string only when valid JSON is typed
                      }
                    }}
                    placeholder="JSON 数组或对象"
                    className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 font-mono text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
                  />
                ) : (
                  <input
                    type="text"
                    value={String(val ?? '')}
                    onChange={(e) => onChange(field.key, e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                  />
                )}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}
