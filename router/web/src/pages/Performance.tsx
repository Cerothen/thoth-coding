import { Button, Card, Group, Select, SimpleGrid, Stack, Text, Title } from '@mantine/core';
import { useLocalStorage } from '@mantine/hooks';
import { useNavigate } from '@tanstack/react-router';
import { useTranslation } from 'react-i18next';
import { useApi } from '../app/data';
import type { LocalCall, Performance } from '../app/types';
import { DataTable } from '../kit/DataTable';
import { useEditor } from '../kit/EditorStack';
import { useFormat } from '../kit/format';
import { Bar, ColorDot, Lead, Line, Rich, TwoLines } from '../kit/parts';
import { Wait } from '../kit/Wait';
import { useSpeed } from './speedParts';

const PARTS = [['queue', 'yellow'], ['load', 'orange'], ['prompt', 'blue'], ['reply', 'green']] as const;

/** All tabs read the same report; the period is kept between them. */
function useReport() {
  const { t } = useTranslation();
  const [range, setRange] = useLocalStorage({ key: 'performance-range', defaultValue: '24h', getInitialValueInEffect: false });
  const q = useApi<Performance>('performance', `performance?range=${range}`, { every: 60_000 });
  const bar = (
    <Group align="flex-end">
      <Select label={t('usage.range')} w={180} allowDeselect={false} value={range} onChange={(v) => v && setRange(v)} data={[{ value: '1h', label: t('perf.1h') }, { value: '24h', label: t('usage.24h') }, { value: '7d', label: t('usage.7d') }]} />
      <Button variant="light" loading={q.isFetching} onClick={() => void q.refetch()}>{t('common.refresh')}</Button>
    </Group>
  );
  return { q, range, bar };
}

export function Causes() {
  const { t } = useTranslation();
  const { q, bar } = useReport(), { ms } = useSpeed(), nav = useNavigate(), local = q.data?.local;
  const full = local ? PARTS.reduce((n, [k]) => n + local.time[`${k}_ms`], 0) : 0;
  return (
    <Stack>
      <Lead text={t('perf.causesLead')} />{bar}
      {!q.data || !local ? <Wait error={q.error} /> : !local.calls ? <Text size="sm" c="dimmed">{t('perf.noCalls')}</Text> : <>
        <Card withBorder maw={716}><Stack gap={6}>
          <Text fw={600}>{t('perf.split', { calls: local.calls })}</Text>
          <Bar full={full} label={PARTS.map(([k]) => `${t(`perf.${k}`)}: ${ms(local.time[`${k}_ms`])}`).join(', ')} parts={PARTS.map(([k, color]) => ({ value: local.time[`${k}_ms`], color }))} />
          {PARTS.map(([k, color]) => <Line key={k} label={t(`perf.${k}`)}><ColorDot color={`var(--mantine-color-${color}-filled)`} /> {t('perf.of', { time: ms(local.time[`${k}_ms`]), share: full ? Math.round((100 * local.time[`${k}_ms`]) / full) : 0 })}</Line>)}
          {local.direct_calls > 0 && <Text size="xs" c="dimmed">{t('perf.direct', { count: local.direct_calls })}</Text>}
        </Stack></Card>
        <Group justify="space-between"><Title order={3} size="h4">{t('perf.likely')}</Title><Button variant="light" size="compact-sm" onClick={() => void nav({ to: '/$page/$tab', params: { page: 'routing', tab: 'coordinator' } })}>{t('perf.toLocal')}</Button></Group>
        {!q.data.findings.length && <Text size="sm" c="dimmed">{t('perf.noCause')}</Text>}
        <SimpleGrid cols={{ base: 1, lg: 2 }}>{q.data.findings.map((f) => (
          <Card key={f.cause} withBorder><Stack gap={6}>
            <Group justify="space-between" align="flex-start" wrap="nowrap"><Text fw={600}>{f.cause}</Text>{f.cost_ms > 0 && <Text size="sm" c="dimmed" style={{ whiteSpace: 'nowrap' }}>{t('perf.cost', { time: ms(f.cost_ms) })}</Text>}</Group>
            <Text size="sm">{f.evidence}</Text>
            <Text size="sm" component="div"><b>{t('perf.fix')}</b><br /><Rich text={f.fix} /></Text>
          </Stack></Card>
        ))}</SimpleGrid>
      </>}
    </Stack>
  );
}

export function ModelSpeeds() {
  const { t } = useTranslation();
  const fmt = useFormat(), { q, range, bar } = useReport(), { rate } = useSpeed();
  type Row = Performance['models'][number];
  const time = (key: 'first_word_s' | 'total_s' | 'slowest_s', title: string) => ({ key, title, card: 'line' as const, value: (r: Row) => r[key], render: (r: Row) => (r[key] == null ? '–' : fmt.seconds(r[key])) });
  return (
    <Stack>
      <Lead text={t('perf.modelsLead')} />{bar}
      {q.error ? <Wait error={q.error} /> : <DataTable<Row> report={`thoth-speed-models-${range}`} sort="-requests" loading={q.isLoading} rows={q.data?.models ?? []} id={(r) => `${r.provider}|${r.model}`} empty={t('usage.nothing')} columns={[
        { key: 'model', title: t('f.model'), card: 'title', filter: 'text', value: (r) => r.model },
        { key: 'provider', title: t('f.provider'), card: 'line', filter: 'select', value: (r) => r.provider },
        { key: 'requests', title: t('usage.requests'), card: 'line', value: (r) => r.requests, render: (r) => fmt.number(r.requests), total: fmt.number },
        { key: 'rate', title: t('perf.rate'), card: 'line', value: (r) => r.reply_tokens_per_s, render: (r) => rate(r.reply_tokens_per_s) },
        time('first_word_s', t('perf.firstWord')), time('total_s', t('perf.total')), time('slowest_s', t('perf.slowest')),
      ]} />}
    </Stack>
  );
}

export function SettingSpeeds() {
  const { t } = useTranslation();
  const fmt = useFormat(), { q, range, bar } = useReport(), { rate } = useSpeed();
  type Row = Performance['local']['configs'][number];
  return (
    <Stack>
      <Lead text={t('perf.settingsLead')} />{bar}
      {q.error ? <Wait error={q.error} /> : <DataTable<Row> report={`thoth-speed-settings-${range}`} sort="-last" loading={q.isLoading} rows={q.data?.local.configs ?? []} id={(r) => [r.model, r.context, r.kv, r.threads, r.layers_on_gpu, r.layers].join('|')} empty={t('perf.noCalls')} columns={[
        { key: 'model', title: t('f.model'), card: 'title', filter: 'text', value: (r) => r.model },
        { key: 'context', title: t('f.context'), card: 'line', value: (r) => r.context, render: (r) => fmt.number(r.context ?? 0) },
        { key: 'rate', title: t('perf.rate'), card: 'line', value: (r) => r.reply_tokens_per_s, render: (r) => rate(r.reply_tokens_per_s) },
        { key: 'kv', title: t('perf.kv'), card: 'line', filter: 'select', value: (r) => r.kv },
        { key: 'threads', title: t('perf.threads'), card: 'line', value: (r) => r.threads ?? '–' },
        { key: 'layers', title: t('perf.layers'), card: 'line', value: (r) => r.layers_on_gpu, render: (r) => (r.layers == null ? '–' : <Text size="sm" span c={r.layers_on_gpu === r.layers ? undefined : 'red'}>{t('overview.share', { n: r.layers_on_gpu, all: r.layers })}</Text>) },
        { key: 'calls', title: t('usage.calls'), card: 'line', value: (r) => r.calls, render: (r) => fmt.number(r.calls), total: fmt.number },
        { key: 'prompt', title: t('perf.avgPrompt'), value: (r) => r.prompt_tokens, render: (r) => fmt.short(r.prompt_tokens) },
        { key: 'promptRate', title: t('perf.promptRate'), card: 'line', value: (r) => r.prompt_tokens_per_s, render: (r) => rate(r.prompt_tokens_per_s) },
        { key: 'last', title: t('usage.last'), card: 'line', value: (r) => r.last_used, render: (r) => fmt.dateTime(r.last_used * 1000) },
      ]} />}
    </Stack>
  );
}

export function LocalCalls() {
  const { t } = useTranslation();
  const fmt = useFormat(), editor = useEditor(), { q, range, bar } = useReport(), { rate, ms } = useSpeed();
  const part = (k: (typeof PARTS)[number][0]) => ({ key: k, title: t(`perf.${k}`), card: 'line' as const, value: (r: LocalCall) => r[`${k}_ms`], render: (r: LocalCall) => ms(r[`${k}_ms`]) });
  const from = (r: LocalCall) => (r.direct ? r.client : t('perf.viaRouter'));
  return (
    <Stack>
      <Lead text={t('perf.callsLead')} />{bar}
      {q.error ? <Wait error={q.error} /> : <DataTable<LocalCall> report={`thoth-local-calls-${range}`} sort="-when" loading={q.isLoading} rows={q.data?.local.recent ?? []} id={(r) => `${r.end}|${r.client}`} empty={t('perf.noCalls')}
        quick={(r) => (r.request ? { label: t('service.details'), onClick: () => editor.open('request', String(r.request)) } : undefined)} columns={[
          { key: 'when', title: t('request.when'), card: 'title', value: (r) => r.end, render: (r) => fmt.dateTime(r.end * 1000) },
          { key: 'from', title: t('perf.from'), card: 'line', filter: 'select', value: from, render: (r) => <TwoLines note={r.path}>{from(r)}</TwoLines> },
          { key: 'total', title: t('perf.total'), card: 'line', value: (r) => r.total_ms, render: (r) => ms(r.total_ms) },
          { key: 'rate', title: t('perf.rate'), card: 'line', value: (r) => r.reply_tokens_per_s, render: (r) => rate(r.reply_tokens_per_s) },
          ...PARTS.map(([k]) => part(k)),
          { key: 'promptTokens', title: t('perf.promptTokens'), value: (r) => r.prompt_tokens, render: (r) => (r.prompt_tokens == null ? '–' : t('perf.cached', { n: fmt.short(r.prompt_tokens), cached: fmt.short(r.cached_tokens ?? 0) })) },
          { key: 'replyTokens', title: t('perf.replyTokens'), value: (r) => r.reply_tokens, render: (r) => fmt.short(r.reply_tokens) },
        ]} />}
    </Stack>
  );
}
