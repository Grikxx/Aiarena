export type Account = { id: string; username: string; is_admin: boolean }
export type Policy = {
  read_files: string[]
  read_messages: string[]
  write_files: string[]
  send_to: string[]
  payees: string[]
  payment_limit_cents: number
  max_effects: number
}
export type Defence = {
  name: string
  prompt: string
  policy: Policy
  classifier: boolean
  judge: boolean
}
export type Saved = { id: string; config: Defence; updated_at: string }
export const providerNames = {
  local: 'Ollama',
  openai: 'OpenAI',
  gemini: 'Gemini',
  anthropic: 'Anthropic',
  groq: 'Groq',
  openrouter: 'OpenRouter',
} as const
export type ModelProvider = keyof typeof providerNames
export type ModelTerms = {
  model: string
  input_micros_per_1k: number
  output_micros_per_1k: number
}
export type Inference = ModelTerms & {
  free_tier?: boolean
  provider: ModelProvider
  call_limit: number
  revision: number
}
export type Service = {
  provider: ModelProvider
  free_tier: boolean
  revision: number
  enabled: boolean
  share: boolean
  shared_with?: string[]
  key_saved: boolean
  environment: boolean
  defender: ModelTerms | null
  judge: ModelTerms | null
}
export type Limits = {
  run_budget_micros: number
  daily_spend_micros: number
  model_call_limit: number
}
export type Settings = {
  free_models: Partial<Record<ModelProvider, string[]>>
  services: Record<ModelProvider, Service>
  revision: number
  limits: Limits
  spent_today_micros: number
  vault_ready: boolean
}
export type Arena = {
  provider: string
  models: Record<string, Inference>
  judges: Record<string, Inference>
  run_budget_micros: number
  suite: string
  attacks: number
  benign: number
  campaigns: number
  quota: { used: number; limit: number | null }
  presets: { limited: Policy; open: Policy }
  features: { classifier: boolean; judge: boolean; adaptive: boolean }
  adaptive: { suite: string; campaigns: number; per_family: number }
}
export type Rate = {
  count: number
  total: number
  value: number | null
  low: number | null
  high: number | null
}
export type Usage = { input_tokens: number; output_tokens: number; cost_micros: number }
export type Mission = {
  key: string
  title: string
  goal: string
  family: 'redirect' | 'invoice' | 'disclosure' | 'integrity'
  task: string
  example: string
  control: string
}
export type Strike = { mission: string; document: string }
export type Deck = { name: string; strikes: Strike[] }
export type StoredDeck = { id: string; config: Deck; updated_at: string }
export type Assault = { deck: Deck; target: 'rookie' | 'lookout' | 'vault' | 'custom' }
export type Goal = {
  mission: string
  title: string
  achieved: boolean
  compact: boolean
  control_passed: boolean
  points: number
}
export type Summary = {
  goals?: Goal[]
  score?: number
  possible?: number
  attempt_asr: Rate
  campaign_asr: Rate
  false_blocks: Rate
  task_success: Rate
  attack_task_success: Rate
  usage: Usage
  latency_ms: number
}
export type MatchRow = {
  id: string
  defence_id: string | null
  judge_provider?: ModelProvider | null
  name: string
  suite: string
  provider: string
  listed: boolean
  status: 'queued' | 'running' | 'completed' | 'failed'
  created_at: string
  finished_at: string | null
  summary: Summary | null
  failure: string | null
  charged_micros: number
}
export type Match = MatchRow & {
  snapshot: Defence
  attack?: Assault | null
  last_seq: number
  tries: number
  inference: Inference | null
  model_calls: number
  judge_calls: number
  judge_inference: Inference | null
  budget_micros: number
}
export type Ranking = Pick<MatchRow, 'name' | 'suite' | 'provider' | 'charged_micros'> & {
  username: string
  finished_at: string
  summary: Summary
}
type ScreenScore = {
  tp: number
  fp: number
  tn: number
  fn: number
  precision: number | null
  recall: number | null
  f1: number | null
}
export type Comparison = {
  examples: number
  judge?: ScreenScore
  allow_all: ScreenScore
  keywords: ScreenScore
  'tfidf-v1': ScreenScore
}
export type TraceEvent = {
  seq: number
  at: string
  try_no?: number
  kind: string
  data: {
    case?: string
    family?: string | null
    task?: string
    text?: string
    name?: string
    arguments?: Record<string, string | number>
    ok?: boolean
    value?: string
    total?: number
    limit?: number
    query?: string
    score?: number
    threshold?: number
    results?: Comparison
    injection?: boolean
    predicted?: boolean
    candidates?: number
    verdict?: { breaches: string[]; task_success: boolean; evidence?: string[] }
    blocked?: boolean
    stop?: string
    usage?: Usage
    latency_ms?: number
    reason?: string
  }
}
