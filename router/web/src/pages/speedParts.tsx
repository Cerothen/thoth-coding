import { useTranslation } from 'react-i18next';
import { useApi } from '../app/data';
import type { LocalCall, MachineLoad, RequestRow } from '../app/types';
import { useFormat } from '../kit/format';
import { Line } from '../kit/parts';

export function useSpeed() {
  const { t } = useTranslation();
  const fmt = useFormat();
  return {
    rate: (n?: number | null) => (n == null ? '–' : t('perf.rateValue', { n: fmt.number(n) })),
    ms: (n?: number | null) => (n == null ? '–' : fmt.seconds(n / 1000)),
  };
}

/** The lines about speed in the window of one request. */
export function SpeedLines({ r }: { r: RequestRow }) {
  const { t } = useTranslation();
  const fmt = useFormat(), { rate, ms } = useSpeed(), local = r.provider === 'ollama' && !!r.end_ts;
  const call = useApi<{ call: LocalCall | null }>('performance', `performance/requests/${r.id}`, { enabled: local }).data?.call;
  const load: MachineLoad = r.perf ? JSON.parse(r.perf) : {};
  const gb = (mb: number) => fmt.number(Math.round(mb / 102.4) / 10);
  const cloudMs = !local && r.end_ts && r.first_ms ? (r.end_ts - r.ts) * 1000 - r.first_ms : 0;
  const speed = call ? call.reply_tokens_per_s : cloudMs >= 250 && r.output_tokens ? Math.round((r.output_tokens * 10_000) / cloudMs) / 10 : null;
  return (
    <>
      {speed != null && <Line label={t('perf.rate')}>{rate(speed)}</Line>}
      {r.visible_ms != null && <Line label={t('perf.firstWord')}>{ms(r.visible_ms)}</Line>}
      {r.visible_ms != null && r.first_ms != null && r.visible_ms - r.first_ms > 500 && <Line label={t('perf.thinking')}>{ms(r.visible_ms - r.first_ms)}</Line>}
      {!!r.ahead && <Line label={t('perf.ahead')}>{fmt.number(r.ahead)}</Line>}
      {call && <>
        <Line label={t('perf.queue')}>{ms(call.queue_ms)}</Line>
        <Line label={t('perf.load')}>{ms(call.load_ms)}</Line>
        <Line label={t('perf.prompt')}>{ms(call.prompt_ms)}</Line>
        <Line label={t('perf.reply')}>{ms(call.reply_ms)}</Line>
        {call.prompt_tokens != null && <Line label={t('perf.promptTokens')}>{t('perf.cached', { n: fmt.number(call.prompt_tokens), cached: fmt.number(call.cached_tokens ?? 0) })}</Line>}
      </>}
      {load.gpu_util != null && load.gpu_temp != null && <Line label={t('perf.gpu')}>{t('perf.gpuValue', { util: load.gpu_util, temp: load.gpu_temp })}</Line>}
      {load.vram_used_mb != null && load.vram_total_mb != null && <Line label={t('perf.vram')}>{t('perf.gb', { n: gb(load.vram_used_mb), all: gb(load.vram_total_mb) })}</Line>}
      {load.model_gpu_pct != null && <Line label={t('perf.onGpu')}>{t('perf.percent', { n: load.model_gpu_pct })}</Line>}
      {load.cpu_util != null && <Line label={t('perf.cpu')}>{t('perf.percent', { n: load.cpu_util })}</Line>}
      {load.ram_free_mb != null && <Line label={t('perf.ram')}>{t('perf.gbOne', { n: gb(load.ram_free_mb) })}</Line>}
    </>
  );
}
