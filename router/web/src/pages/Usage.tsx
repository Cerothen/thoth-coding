import { Group, Select, Stack, Text } from '@mantine/core';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useApi, useHub } from '../app/data';
import type { UsageRow } from '../app/types';
import { DataTable } from '../kit/DataTable';
import { useFormat } from '../kit/format';
import { Lead, TwoLines } from '../kit/parts';
import { Wait } from '../kit/Wait';

export function useRange() {
  const { t } = useTranslation();
  const [range, setRange] = useState('7d');
  return [range, <Select key="range" label={t('usage.range')} w={180} allowDeselect={false} value={range} onChange={(v) => v && setRange(v)} data={[{ value: '24h', label: t('usage.24h') }, { value: '7d', label: t('usage.7d') }, { value: '30d', label: t('usage.30d') }]} />] as const;
}

export function Today() {
  const { t } = useTranslation();
  const fmt = useFormat(), q = useHub();
  if (!q.data) return <Wait error={q.error} />;
  const n = (key: 'requests' | 'input_tokens' | 'output_tokens' | 'errors' | 'escalations', title: string) => ({ key, title, card: 'line' as const, value: (r: UsageRow) => r[key], render: (r: UsageRow) => fmt.number(r[key]), total: fmt.number });
  return (
    <Stack>
      <Lead text={t('usage.todayLead')} />
      <DataTable<UsageRow> report="thoth-last-24-hours" sort="-requests" rows={q.data.usage.rows} id={(r) => `${r.alias}|${r.provider}`} empty={t('usage.nothing')} columns={[
        { key: 'alias', title: t('f.alias'), card: 'title', filter: 'select', value: (r) => r.alias },
        { key: 'provider', title: t('f.provider'), card: 'line', filter: 'select', value: (r) => r.provider },
        n('requests', t('usage.requests')), n('input_tokens', t('usage.in')), n('output_tokens', t('usage.out')), n('errors', t('usage.errors')), n('escalations', t('usage.escalations')),
        { key: 'latency', title: t('usage.latency'), card: 'line', value: (r) => r.avg_latency_ms, render: (r) => fmt.seconds(r.avg_latency_ms / 1000) },
      ]} />
    </Stack>
  );
}

interface TokenRow { name: string; detail?: string; requests: number; input_tokens: number; output_tokens: number; errors: number; series: number[] }
/** The course of a number, without axes: the figures are in the columns beside it. */
function Course({ points }: { points: number[] }) {
  const max = Math.max(1, ...points), step = 160 / Math.max(1, points.length - 1);
  return <svg width={160} height={28} aria-hidden><polyline fill="none" stroke="var(--mantine-primary-color-filled)" strokeWidth={2} strokeLinejoin="round" points={points.map((v, i) => `${(i * step).toFixed(1)},${(27 - (v / max) * 25).toFixed(1)}`).join(' ')} /></svg>;
}
export function Tokens() {
  const { t } = useTranslation();
  const fmt = useFormat(), [range, picker] = useRange(), [group, setGroup] = useState('provider');
  const q = useApi<{ rows: TokenRow[]; bucket: string; note?: string }>('tokens', `usage/history?group=${group}&range=${range}`);
  const n = (key: 'requests' | 'input_tokens' | 'output_tokens' | 'errors', title: string) => ({ key, title, card: 'line' as const, value: (r: TokenRow) => r[key], render: (r: TokenRow) => fmt.number(r[key]), total: fmt.number });
  return (
    <Stack>
      <Lead text={t('usage.tokensLead')} />
      <Group><Select label={t('usage.per')} w={180} allowDeselect={false} value={group} onChange={(v) => v && setGroup(v)} data={[{ value: 'provider', label: t('f.provider') }, { value: 'subagent', label: t('usage.agent') }, { value: 'model', label: t('f.model') }, { value: 'alias', label: t('f.alias') }]} />{picker}</Group>
      {q.error ? <Wait error={q.error} /> : <DataTable<TokenRow> report={`thoth-tokens-${group}-${range}`} sort="-requests" loading={q.isLoading} rows={q.data?.rows ?? []} id={(r) => `${r.name}|${r.detail ?? ''}`} empty={t('usage.nothing')} columns={[
        { key: 'name', title: t('f.name'), card: 'title', filter: 'text', value: (r) => r.name, render: (r) => <TwoLines note={r.detail}>{r.name}</TwoLines> },
        n('requests', t('usage.requests')), n('input_tokens', t('usage.in')), n('output_tokens', t('usage.out')), n('errors', t('usage.errors')),
        { key: 'course', title: t('usage.course', { bucket: q.data?.bucket ?? '' }), noSort: true, value: (r) => r.series.join(' '), render: (r) => <Course points={r.series} /> },
      ]} />}
      {q.data?.note && <Text size="xs" c="dimmed">{q.data.note}</Text>}
    </Stack>
  );
}

interface ToolRow { name: string; server: string; calls: number; failed: number; with_result: number; avg_result_bytes?: number | null; clients: string[]; last_used?: number }
export function Tools() {
  const { t } = useTranslation();
  const fmt = useFormat(), [range, picker] = useRange(), [group, setGroup] = useState('tool');
  const q = useApi<{ rows: ToolRow[] }>('tools', `requests/tools?group=${group}&range=${range}`);
  return (
    <Stack>
      <Lead text={t('usage.toolsLead')} />
      <Group><Select label={t('usage.per')} w={180} allowDeselect={false} value={group} onChange={(v) => v && setGroup(v)} data={[{ value: 'tool', label: t('usage.tool') }, { value: 'server', label: t('usage.server') }]} />{picker}</Group>
      {q.error ? <Wait error={q.error} /> : <DataTable<ToolRow> report={`thoth-tools-${group}-${range}`} sort="-calls" loading={q.isLoading} rows={q.data?.rows ?? []} id={(r) => `${r.server}|${r.name}`} empty={t('usage.noTools')} columns={[
        { key: 'name', title: t('f.name'), card: 'title', filter: 'text', value: (r) => r.name },
        ...(group === 'tool' ? [{ key: 'server', title: t('usage.server'), card: 'line' as const, filter: 'select' as const, value: (r: ToolRow) => r.server }] : []),
        { key: 'calls', title: t('usage.calls'), card: 'line', value: (r) => r.calls, render: (r) => fmt.number(r.calls), total: fmt.number },
        { key: 'failed', title: t('usage.failed'), card: 'line', value: (r) => r.failed, total: fmt.number, render: (r) => (r.with_result ? <Text size="sm" span c={r.failed ? 'red' : undefined}>{t('overview.share', { n: r.failed, all: r.with_result })}</Text> : t('usage.unknown')) },
        { key: 'size', title: t('usage.size'), card: 'line', value: (r) => r.avg_result_bytes, render: (r) => fmt.bytes(r.avg_result_bytes) },
        { key: 'clients', title: t('nav.clients'), card: 'line', filter: 'text', value: (r) => r.clients.join(', ') },
        { key: 'last', title: t('usage.last'), card: 'line', value: (r) => r.last_used, render: (r) => (r.last_used ? fmt.dateTime(r.last_used * 1000) : '–') },
      ]} />}
    </Stack>
  );
}
