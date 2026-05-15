'use client'

import { useState, useRef, useEffect } from 'react'
import {
  Play, Square, Terminal, Brain, Monitor, Globe, Zap,
  Settings, Activity, Code, Database, Loader2,
  Cpu, Sparkles, CheckCircle2, AlertCircle,
  Wrench, FileText, Search, Command,
} from 'lucide-react'

interface AgentStep {
  step: number
  thought: string
  action: string | null
  observation: string | null
}

interface AgentMetrics {
  total_steps: number
  tool_calls: Record<string, number>
  llm_calls: number
  llm_tokens: number
  errors: number
  elapsed_seconds: number
}

interface ApprovalRequest {
  taskId: string
  approvalId: string
  action: string
  risk: string
  description: string
}

interface AgentProgress {
  label: string
  detail: string
}

const PROVIDERS: Record<string, { name: string; models: string[] }> = {
  openai: { name: 'OpenAI', models: ['gpt-4o', 'gpt-4.1', 'o4-mini'] },
  anthropic: { name: 'Anthropic', models: ['claude-sonnet-4-6', 'claude-opus-4-7'] },
  deepseek: { name: 'DeepSeek', models: ['deepseek-chat', 'deepseek-reasoner'] },
  groq: { name: 'Groq', models: ['llama-3.3-70b-versatile', 'mixtral-8x7b-32768'] },
  ollama: { name: 'Ollama (Local)', models: ['llama3.2', 'qwen3', 'deepseek-r1'] },
}

type PermissionMode = 'safe' | 'review' | 'auto'

const PERMISSION_MODES: Array<{
  value: PermissionMode
  label: string
  hint: string
}> = [
  { value: 'safe', label: 'Safe', hint: 'Blocks dangerous actions' },
  { value: 'review', label: 'Review', hint: 'Asks before risky actions' },
  { value: 'auto', label: 'Auto', hint: 'Runs without prompts' },
]

const ACTION_ICONS: Record<string, any> = {
  shell: Terminal, read_file: FileText, write_file: Code,
  edit_file: Wrench, web_search: Search, web_fetch: Globe,
  python: Command, think: Brain, finish: CheckCircle2,
  computer_use: Monitor, browser: Globe,
}

const ACTION_RISK: Record<string, 'safe' | 'moderate' | 'dangerous'> = {
  think: 'safe',
  read_file: 'safe',
  browser_get_text: 'safe',
  browser_screenshot: 'safe',
  finish: 'safe',
  web_search: 'moderate',
  web_fetch: 'moderate',
  python: 'moderate',
  browser_navigate: 'moderate',
  browser_click: 'moderate',
  browser_type: 'moderate',
  browser_evaluate: 'moderate',
  shell: 'dangerous',
  write_file: 'dangerous',
  edit_file: 'dangerous',
  computer_use: 'dangerous',
  computer_use_vision: 'dangerous',
}

const MODE_BADGE: Record<PermissionMode, string> = {
  safe: 'Strict block',
  review: 'Human review',
  auto: 'Unattended',
}

const MODE_POLICY: Record<PermissionMode, string> = {
  safe: 'Dangerous actions are blocked.',
  review: 'Dangerous actions require approval.',
  auto: 'All actions run without approval prompts.',
}

const VERSION = '0.2.0'

function apiUrl(path: string) {
  if (typeof window === 'undefined') return path
  return `${window.location.origin}${path}`
}

function wsUrl() {
  if (typeof window === 'undefined') return '/ws'
  const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
  return `${protocol}://${window.location.host}/ws`
}

export default function Dashboard() {
  const [task, setTask] = useState('')
  const [provider, setProvider] = useState('deepseek')
  const [model, setModel] = useState('deepseek-chat')
  const [running, setRunning] = useState(false)
  const [steps, setSteps] = useState<AgentStep[]>([])
  const [result, setResult] = useState<string | null>(null)
  const [metrics, setMetrics] = useState<AgentMetrics | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [computerEnabled, setComputerEnabled] = useState(false)
  const [browserEnabled, setBrowserEnabled] = useState(false)
  const [connected, setConnected] = useState(false)
  const [configLoaded, setConfigLoaded] = useState(false)
  const [permissionMode, setPermissionMode] = useState<PermissionMode>('review')
  const [taskId, setTaskId] = useState<string | null>(null)
  const [approval, setApproval] = useState<ApprovalRequest | null>(null)
  const [progress, setProgress] = useState<AgentProgress | null>(null)
  const wsRef = useRef<WebSocket | null>(null)
  const taskIdRef = useRef<string | null>(null)
  const stepsEndRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    stepsEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [steps])

  useEffect(() => {
    taskIdRef.current = taskId
  }, [taskId])

  useEffect(() => {
    fetch(apiUrl('/api/config'))
      .then(r => r.ok ? r.json() : null)
      .then(cfg => {
        if (!cfg) return
        if (typeof cfg.provider === 'string' && PROVIDERS[cfg.provider]) {
          setProvider(cfg.provider)
          const models = PROVIDERS[cfg.provider].models
          setModel(typeof cfg.model === 'string' && cfg.model ? cfg.model : models[0])
        }
        if (cfg.permission_mode === 'safe' || cfg.permission_mode === 'review' || cfg.permission_mode === 'auto') {
          setPermissionMode(cfg.permission_mode)
        }
      })
      .catch(() => {})
      .finally(() => setConfigLoaded(true))
  }, [])

  // Auto-connect to status
  useEffect(() => {
    const ws = new WebSocket(wsUrl())
    ws.onopen = () => setConnected(true)
    ws.onclose = () => setConnected(false)
    ws.onerror = () => setConnected(false)

    const ping = setInterval(() => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: 'ping' }))
      }
    }, 30000)

    return () => {
      clearInterval(ping)
      ws.close()
    }
  }, [])

  const handleRun = () => {
    if (!task.trim() || !configLoaded) return
    setRunning(true)
    setSteps([])
    setResult(null)
    setError(null)
    setMetrics(null)
    setTaskId(null)
    setApproval(null)
    setProgress({ label: 'Starting', detail: 'Connecting to the local agent server...' })
    taskIdRef.current = null

    const ws = new WebSocket(wsUrl())
    wsRef.current = ws

    ws.onopen = () => {
      ws.send(JSON.stringify({
        type: 'run',
        payload: {
          task: task.trim(), provider, model,
          enable_computer: computerEnabled, enable_browser: browserEnabled,
          permission_mode: permissionMode,
        }
      }))
    }

    ws.onmessage = (event) => {
      const data = JSON.parse(event.data)

      if (data.type === 'started' && data.task_id) {
        const startedTaskId = String(data.task_id)
        taskIdRef.current = startedTaskId
        setTaskId(startedTaskId)
        setProgress({ label: 'Planning', detail: 'Waiting for the model to return a plan...' })
      } else if (data.type === 'plan') {
        const activeTaskId = taskIdRef.current
        if (activeTaskId && data.task_id && data.task_id !== activeTaskId) return
        const state = String(data.state || '')
        setProgress({
          label: state === 'plan_ready' ? 'Plan ready' : 'Planning',
          detail: String(data.message || data.plan || 'Building a plan...'),
        })
      } else if (data.type === 'state') {
        const activeTaskId = taskIdRef.current
        if (activeTaskId && data.task_id && data.task_id !== activeTaskId) return
        const state = String(data.state || 'working')
        const label = state === 'thinking' ? 'Thinking' : state === 'acting' ? 'Acting' : 'Working'
        setProgress({
          label,
          detail: String(data.message || data.thought || 'Agent is working...'),
        })
      } else if (data.type === 'step') {
        const activeTaskId = taskIdRef.current
        if (activeTaskId && data.task_id && data.task_id !== activeTaskId) return
        setProgress(null)
        setSteps(prev => [...prev, {
          step: data.step,
          thought: data.thought,
          action: data.action,
          observation: data.observation,
        }])
      } else if (data.type === 'complete') {
        const activeTaskId = taskIdRef.current
        if (activeTaskId && data.task_id && data.task_id !== activeTaskId) return
        if (data.trace) setSteps(data.trace)
        setResult(data.result)
        setMetrics(data.metrics || null)
        setApproval(null)
        setProgress(null)
        setRunning(false)
        ws.close()
      } else if (data.type === 'error') {
        const activeTaskId = taskIdRef.current
        if (activeTaskId && data.task_id && data.task_id !== activeTaskId) return
        setError(data.error)
        setApproval(null)
        setProgress(null)
        setRunning(false)
        ws.close()
      } else if (data.type === 'approval_required') {
        const activeTaskId = taskIdRef.current
        if (activeTaskId && data.task_id && data.task_id !== activeTaskId) return
        setProgress({ label: 'Waiting for approval', detail: String(data.description || 'Review the requested action.') })
        setApproval({
          taskId: String(data.task_id || ''),
          approvalId: String(data.approval_id || ''),
          action: String(data.action || ''),
          risk: String(data.risk || ''),
          description: String(data.description || ''),
        })
      }
    }

    ws.onerror = () => {
      if (permissionMode === 'review') {
        setError('Review mode needs a live WebSocket connection for approvals.')
        setRunning(false)
        return
      }
      // Try HTTP fallback
      fetch(apiUrl('/api/run'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          task: task.trim(), provider, model,
          enable_computer: computerEnabled, enable_browser: browserEnabled,
          permission_mode: permissionMode,
        }),
      })
        .then(async r => {
          const d = await r.json().catch(() => ({}))
          if (!r.ok) throw new Error(d.detail || d.error || `HTTP ${r.status}`)
          return d
        })
        .then(d => {
          if (d.status === 'started') {
            const startedTaskId = d.task_id || null
            taskIdRef.current = startedTaskId
            setTaskId(startedTaskId)
            setProgress({ label: 'Running', detail: 'Task started through HTTP fallback...' })
            pollStatus(d.task_id || '')
          }
          else { setProgress(null); setError(d.detail || d.error || 'Failed to start task'); setRunning(false) }
        })
        .catch((err) => {
          setProgress(null)
          setError(err.message || 'Cannot connect to agent server')
          setRunning(false)
        })
    }

    ws.onclose = () => { wsRef.current = null }
  }

  const pollStatus = (activeTaskId: string) => {
    const interval = setInterval(async () => {
      try {
        const endpoint = activeTaskId ? apiUrl(`/api/tasks/${activeTaskId}`) : apiUrl('/api/status')
        const r = await fetch(endpoint)
        const s = await r.json()
        if (s.trace) setSteps(s.trace)
        const isRunning = s.running ?? s.status === 'running'
        if (!isRunning) {
          clearInterval(interval)
          setRunning(false)
          if (s.result) setResult(s.result)
          if (s.metrics) setMetrics(s.metrics)
          if (s.error) setError(s.error)
        }
      } catch { clearInterval(interval); setRunning(false) }
    }, 1000)
  }

  const handleCancel = () => {
    wsRef.current?.send(JSON.stringify({ type: 'cancel', task_id: taskId || '' }))
    setApproval(null)
    setProgress(null)
    setRunning(false)
  }

  const answerApproval = (approved: boolean) => {
    if (!approval) return
    wsRef.current?.send(JSON.stringify({
      type: 'approval',
      task_id: approval.taskId,
      approval_id: approval.approvalId,
      approved,
    }))
    setApproval(null)
    setProgress({ label: approved ? 'Approved' : 'Denied', detail: 'Sending your decision to the agent...' })
  }

  const modelOptions = (() => {
    const base = PROVIDERS[provider]?.models || []
    return model && !base.includes(model) ? [model, ...base] : base
  })()

  return (
    <div className="flex h-screen bg-surface-950">
      {/* ── Sidebar ── */}
      <aside className="w-60 bg-surface-900 border-r border-surface-700 flex flex-col shrink-0">
        <div className="p-4 border-b border-surface-700">
          <div className="flex items-center gap-2">
            <div className={`w-8 h-8 rounded-lg flex items-center justify-center ${running ? 'agent-active bg-primary-500' : 'bg-primary-600'}`}>
              <Sparkles className="w-5 h-5 text-white" />
            </div>
            <div>
              <div className="text-sm font-bold">TaskTraceAI</div>
              <div className="text-[10px] text-surface-400">v{VERSION} Beta</div>
            </div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {[
            { icon: Terminal, label: 'Agent', active: true },
            { icon: Activity, label: 'Monitor' },
            { icon: Database, label: 'Memory' },
            { icon: Code, label: 'Tools' },
            { icon: Settings, label: 'Settings' },
          ].map(({ icon: Icon, label, active }) => (
            <button
              key={label}
              className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-xs transition-colors ${
                active ? 'bg-primary-500/20 text-primary-400' : 'text-surface-400 hover:bg-surface-800 hover:text-white'
              }`}
            >
              <Icon className="w-4 h-4" /> {label}
            </button>
          ))}
        </nav>

        <div className="p-3 border-t border-surface-700 space-y-2">
          <div className="flex items-center gap-2 text-xs">
            <div className={`w-2 h-2 rounded-full ${running ? 'bg-green-400 animate-pulse' : connected ? 'bg-green-500' : 'bg-red-500'}`} />
            <span className="text-surface-400">{running ? 'Processing' : connected ? 'Connected' : 'Disconnected'}</span>
          </div>
          {metrics && (
            <div className="text-[10px] text-surface-500 space-y-0.5">
              <div>Steps: {metrics.total_steps} | LLM: {metrics.llm_calls}</div>
              <div>Errors: {metrics.errors} | Time: {metrics.elapsed_seconds}s</div>
            </div>
          )}
        </div>
      </aside>

      {/* ── Main ── */}
      <main className="flex-1 flex flex-col min-w-0">
        {/* Header */}
        <header className="h-14 border-b border-surface-700 flex items-center px-4 shrink-0 gap-3">
          <select
            value={provider}
            onChange={(e) => { setProvider(e.target.value); setModel(PROVIDERS[e.target.value]?.models[0] || '') }}
            className="bg-surface-800 border border-surface-600 rounded-lg px-2.5 py-1 text-xs"
          >
            {Object.entries(PROVIDERS).map(([k, v]) => (
              <option key={k} value={k}>{v.name}</option>
            ))}
          </select>
          <select
            value={model}
            onChange={(e) => setModel(e.target.value)}
            className="bg-surface-800 border border-surface-600 rounded-lg px-2.5 py-1 text-xs"
          >
            {modelOptions.map(m => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>

          <div className="h-5 w-px bg-surface-700" />

          <label className="flex items-center gap-1.5 text-xs text-surface-400 cursor-pointer">
            <input type="checkbox" checked={computerEnabled} onChange={e => setComputerEnabled(e.target.checked)} className="rounded" />
            <Monitor className="w-3.5 h-3.5" />
          </label>
          <label className="flex items-center gap-1.5 text-xs text-surface-400 cursor-pointer">
            <input type="checkbox" checked={browserEnabled} onChange={e => setBrowserEnabled(e.target.checked)} className="rounded" />
            <Globe className="w-3.5 h-3.5" />
          </label>

          <div className="h-5 w-px bg-surface-700" />
          <select
            value={permissionMode}
            onChange={(e) => setPermissionMode(e.target.value as PermissionMode)}
            className="bg-surface-800 border border-surface-600 rounded-lg px-2.5 py-1 text-xs"
            title="Permission mode"
          >
            {PERMISSION_MODES.map((mode) => (
              <option key={mode.value} value={mode.value}>
                {mode.label}
              </option>
            ))}
          </select>

          <div className="flex-1" />
          <span className="text-[10px] text-surface-600">{steps.length} steps</span>
        </header>

        {/* Output */}
        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          <div className="rounded-lg border border-surface-700 bg-surface-900/70 px-3 py-2">
            <div className="flex items-center gap-2 text-[11px]">
              <AlertCircle className="w-3.5 h-3.5 text-primary-400" />
              <span className="text-surface-300">
                Risk policy: <span className="font-semibold">{MODE_BADGE[permissionMode]}</span>
              </span>
              <span className="text-surface-500">({MODE_POLICY[permissionMode]})</span>
            </div>
          </div>

          {steps.length === 0 && !running && !result && !error && (
            <div className="flex flex-col items-center justify-center h-full text-surface-500">
              <div className="w-20 h-20 rounded-full bg-surface-800 flex items-center justify-center mb-4">
                <Brain className="w-10 h-10" />
              </div>
              <h2 className="text-lg font-semibold mb-1 text-surface-300">Local Agent Console</h2>
              <p className="text-xs max-w-lg text-center leading-relaxed">
                Pick a permission mode, describe one concrete task, and run.
                Every action is traced so you can review what happened and why.
              </p>
              <div className="mt-4 grid grid-cols-1 md:grid-cols-3 gap-2 w-full max-w-3xl">
                {PERMISSION_MODES.map((mode) => (
                  <div
                    key={mode.value}
                    className={`rounded-lg border px-3 py-2 text-left ${
                      permissionMode === mode.value
                        ? 'border-primary-500 bg-primary-500/10 text-primary-200'
                        : 'border-surface-700 bg-surface-900 text-surface-400'
                    }`}
                  >
                    <div className="text-xs font-semibold">{mode.label}</div>
                    <div className="text-[10px] mt-0.5">{mode.hint}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {steps.map((step, i) => {
            const Icon = ACTION_ICONS[step.action || ''] || Zap
            const risk = ACTION_RISK[step.action || ''] || 'moderate'
            const riskClass = risk === 'dangerous'
              ? 'text-red-300 bg-red-500/10 border border-red-500/30'
              : risk === 'moderate'
                ? 'text-amber-300 bg-amber-500/10 border border-amber-500/30'
                : 'text-emerald-300 bg-emerald-500/10 border border-emerald-500/30'
            return (
              <div key={i} className="animate-fade-in" style={{ animationDelay: `${i * 30}ms` }}>
                <div className="bg-surface-900 border border-surface-700/50 rounded-lg overflow-hidden hover:border-surface-600 transition-colors">
                  <div className="flex items-center gap-2 px-3 py-1.5 bg-surface-800/50 border-b border-surface-700/50">
                    <span className="text-[10px] font-mono text-primary-400 bg-primary-500/10 px-1.5 py-0.5 rounded">
                      #{step.step}
                    </span>
                    <Icon className="w-3 h-3 text-surface-400" />
                    <span className="text-[10px] text-surface-500">{step.action}</span>
                    <span className={`text-[9px] px-1.5 py-0.5 rounded ${riskClass}`}>
                      {risk}
                    </span>
                    <div className="flex-1" />
                    <span className="text-[10px] text-surface-600">
                      {step.action === 'finish' ? 'Complete' : '...'}
                    </span>
                  </div>
                  <div className="p-3 space-y-2">
                    <div>
                      <div className="text-[10px] text-surface-500 mb-0.5 uppercase tracking-wide">Thought</div>
                      <p className="text-xs text-surface-200 leading-relaxed">{step.thought}</p>
                    </div>
                    {step.observation && (
                      <div>
                        <div className="text-[10px] text-surface-500 mb-0.5 uppercase tracking-wide">Result</div>
                        <div className="text-[11px] text-surface-400 font-mono bg-surface-950 rounded p-2 max-h-24 overflow-y-auto whitespace-pre-wrap">
                          {step.observation.length > 400 ? step.observation.slice(0, 400) + '...' : step.observation}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )
          })}

          {running && (
            <div className="flex items-center gap-2 px-3 py-2 bg-primary-500/10 border border-primary-500/20 rounded-lg animate-pulse">
              <Loader2 className="w-4 h-4 text-primary-400 animate-spin" />
              <div className="min-w-0">
                <div className="text-xs text-primary-300">{progress?.label || 'Agent working'}</div>
                <div className="text-[10px] text-primary-200/70 truncate">
                  {progress?.detail || 'Waiting for the next event...'}
                </div>
              </div>
            </div>
          )}

          {approval && (
            <div className="bg-amber-500/10 border border-amber-500/30 rounded-lg p-3 animate-slide-up">
              <div className="flex items-center gap-2 mb-2">
                <AlertCircle className="w-4 h-4 text-amber-300" />
                <span className="text-sm font-semibold text-amber-300">Approval required</span>
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-200 border border-amber-500/30">
                  {approval.risk}
                </span>
              </div>
              <div className="text-xs text-surface-200">
                <span className="font-semibold">{approval.action}</span>
                <span className="text-surface-500"> - </span>
                <span>{approval.description}</span>
              </div>
              <div className="mt-3 flex gap-2">
                <button
                  onClick={() => answerApproval(true)}
                  className="px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-600 text-white text-xs font-medium"
                >
                  Approve
                </button>
                <button
                  onClick={() => answerApproval(false)}
                  className="px-3 py-1.5 rounded-lg bg-surface-800 hover:bg-surface-700 text-surface-200 text-xs border border-surface-600"
                >
                  Deny
                </button>
              </div>
            </div>
          )}

          {result && (
            <div className="bg-emerald-500/10 border border-emerald-500/20 rounded-lg p-3 animate-slide-up">
              <div className="flex items-center gap-2 mb-1.5">
                <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                <span className="text-sm font-semibold text-emerald-400">Complete</span>
                {metrics && (
                  <span className="text-[10px] text-emerald-600 ml-auto">
                    {metrics.elapsed_seconds}s | {metrics.total_steps} steps | {metrics.llm_calls} calls
                  </span>
                )}
              </div>
              <p className="text-xs text-surface-200 whitespace-pre-wrap">{result}</p>
            </div>
          )}

          {error && (
            <div className="bg-red-500/10 border border-red-500/20 rounded-lg p-3 animate-slide-up">
              <div className="flex items-center gap-2 mb-1">
                <AlertCircle className="w-4 h-4 text-red-400" />
                <span className="text-sm font-semibold text-red-400">Error</span>
              </div>
              <p className="text-xs text-surface-300">{error}</p>
            </div>
          )}

          <div ref={stepsEndRef} />
        </div>

        {/* Input */}
        <div className="p-3 border-t border-surface-700 bg-surface-900">
          <div className="flex gap-2">
            <textarea
              ref={inputRef}
              value={task}
              onChange={(e) => setTask(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleRun() }
              }}
              placeholder="Describe one concrete task... (e.g. 'Open GitHub Trending for Python and summarize the top 5 repositories')"
              className="flex-1 bg-surface-800 border border-surface-600 rounded-lg px-3 py-2 text-xs
                        placeholder:text-surface-500 focus:outline-none focus:border-primary-500 resize-none"
              rows={3}
              disabled={running}
            />
            {!running ? (
              <button onClick={handleRun} disabled={!task.trim() || !configLoaded}
                className="flex items-center gap-1.5 px-4 py-2 bg-primary-500 hover:bg-primary-600
                          disabled:opacity-50 disabled:cursor-not-allowed text-white rounded-lg
                          font-medium text-xs transition-all active:scale-[0.98]">
                <Play className="w-3.5 h-3.5" /> {configLoaded ? 'Run' : 'Loading'}
              </button>
            ) : (
              <button onClick={handleCancel}
                className="flex items-center gap-1.5 px-4 py-2 bg-red-500 hover:bg-red-600
                          text-white rounded-lg font-medium text-xs transition-all">
                <Square className="w-3.5 h-3.5" /> Stop
              </button>
            )}
          </div>
          <div className="flex gap-3 mt-1.5 text-[10px] text-surface-600">
            <span>Enter to submit</span><span>Shift+Enter new line</span>
            <span className="ml-auto">
              Mode: {PERMISSION_MODES.find(m => m.value === permissionMode)?.label}
            </span>
          </div>
        </div>
      </main>
    </div>
  )
}
