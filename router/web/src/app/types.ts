/** What the Hub's API answers. Only the fields that the pages use. */
export type State = 'ok' | 'expiring' | 'failing' | 'disabled' | 'unchecked';
export interface Provider { name: string; type: string; tier: number; weight: number; enabled: boolean; state: State; auth?: string; last_ok?: string; last_error?: string; expires_at?: string; cookie_age?: string }
export interface ServiceLink { label: string; path?: string; https?: string; hub?: string; file?: string; note?: string }
export interface Service { name: string; title: string; purpose: string; component: string; unit?: string; port?: number; public?: boolean; probe?: string; scheme?: string; path?: string; bind: string; listen?: string; listen_default?: string; login?: string; links?: ServiceLink[]; config?: string; credential_path?: string; docs?: string; health?: { ok: boolean } }
export interface UsageRow { alias: string; provider: string; requests: number; input_tokens: number; output_tokens: number; errors: number; avg_latency_ms: number; escalations: number }
export interface Hub {
  me?: { user: string; method?: string; terminal?: boolean; appearance?: { theme: string; language: string } };
  services: Service[]; versions: Record<string, string>;
  credentials: { providers: Provider[]; checked_at: string | null };
  aliases: { name: string; description: string; escalate_to?: string; targets: string[] }[];
  health: { status: string; gpu?: { name: string; memory_used_mb: number; memory_total_mb: number; utilization_pct: number } | null; ollama_loaded?: { name: string; gpu_pct: number }[] };
  usage: { rows: UsageRow[] };
  setup: { keys_file?: string; ports?: { name: string; port: string | number }[] };
  updates: { last_run?: string; last_outcome?: string };
  notify: { configured?: boolean; format?: string; last_delivery?: string; last_error?: string };
}
export interface AliasSettings { name: string; description: string; local: boolean; local_fallback: boolean; escalate_to: string; shipped: boolean; default: boolean; targets: { provider: string; model: string }[] }
export interface Routing {
  providers: { name: string; type: string; plan?: string; plans: string[]; enabled: boolean; tier: number; weight: number; privacy_ok: boolean; price_in: number; price_out: number; prepaid: number }[];
  editor: { aliases: AliasSettings[]; providers: { name: string; type: string; enabled: boolean; models: string[] }[] };
}
export interface Agent { name: string; description: string; model: string; tools: string; disallowedTools: string; prompt: string; shipped?: boolean; modified?: boolean; removed?: boolean }
export interface Agents { agents: Agent[]; models: { name: string; routes_to: string }[] }
export type Rules = Record<'deny' | 'ask' | 'allow', string[]>;
export type AccessEntry = { rules?: Partial<Rules> } & Record<string, string | Partial<Rules> | undefined>;
export interface AccessSettings { default: AccessEntry; models: Record<string, AccessEntry>; agents: Record<string, AccessEntry> }
export interface Access { settings: AccessSettings; areas: { area: string; description: string }[]; modes: { mode: string; description: string }[]; agents: { name: string }[]; models: string[]; coordinator: string; customised: boolean }
export interface McpConfig { url?: string; command?: string; args?: string[]; env?: Record<string, string>; headers?: Record<string, string> }
export interface McpServer { name: string; kind: string; state: string; status: string; enabled: boolean; openwebui?: string; config: McpConfig }
export interface Mcp { servers: McpServer[]; error?: string; user?: string }
export type AreaModes = Record<string, string>;
export interface ThothMcp { registration?: { registered?: boolean; key_ok?: boolean; user?: string; url?: string; problem?: string }; areas: { area: string; description: string }[]; modes: string[]; clients: string[]; tools: { name: string; area: string; mode: string }[]; access: { defaults: AreaModes; clients: Record<string, AreaModes> } }
export interface RouterKey { client: string; key: string; builtin: boolean }
export interface RequestRow { id: number; ts: number; end_ts?: number; client: string; session?: string; agent?: string; agent_type?: string; request_class?: string; prompt_id?: string; alias: string; provider?: string; model?: string; target?: string; escalated?: boolean; outcome?: string; status?: number; input_tokens?: number; output_tokens?: number; tools?: string; preview?: string; prompt?: string; reply?: string; first_ms?: number | null; visible_ms?: number | null; cached_tokens?: number | null; ahead?: number | null; perf?: string | null }
/** One call as Ollama saw it, in ms. */
export interface LocalCall { end: number; client: string; path: string; status: number; direct: boolean; request?: number | null; total_ms: number; queue_ms: number; load_ms: number; prompt_ms: number; reply_ms: number; prompt_tokens?: number | null; new_prompt_tokens?: number | null; cached_tokens?: number | null; reply_tokens?: number | null; prompt_tokens_per_s?: number | null; reply_tokens_per_s?: number | null; config: OllamaConfig }
export interface OllamaConfig { model?: string; context?: number; kv?: string; threads?: number | null; layers_on_gpu?: number | null; layers?: number | null }
/** How busy the machine was during a local request. */
export interface MachineLoad { gpu_util?: number; gpu_temp?: number; gpu_power_w?: number; gpu_clock_mhz?: number; gpu_clock_max_mhz?: number; vram_used_mb?: number; vram_total_mb?: number; cpu_util?: number; ram_free_mb?: number; swap_used_mb?: number; model_gpu_pct?: number; context?: number }
export interface Performance {
  findings: { cause: string; evidence: string; fix: string; cost_ms: number }[];
  models: { provider: string; model: string; requests: number; first_word_s?: number | null; total_s?: number | null; slowest_s: number; reply_tokens_per_s?: number | null }[];
  local: { calls: number; direct_calls: number; time: { queue_ms: number; load_ms: number; prompt_ms: number; reply_ms: number; total_ms: number }; configs: (OllamaConfig & { calls: number; last_used: number; prompt_tokens?: number | null; prompt_tokens_per_s?: number | null; reply_tokens_per_s?: number | null })[]; recent: LocalCall[] };
}
export interface LiveRequest extends RequestRow { seconds: number; stopping?: boolean }
export interface SessionRow { id: string; title?: string; live: boolean; compressed?: boolean; started: number; updated: number; subagents: number; size: number }
