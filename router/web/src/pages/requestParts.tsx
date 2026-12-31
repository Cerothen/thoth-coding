import { Badge, Code, Group, Text } from '@mantine/core';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { api, reload } from '../app/api';
import type { RequestRow } from '../app/types';
import i18n from '../i18n';
import { attempt, done } from '../kit/notify';

/** Who in a Claude Code session sent it, or nothing for other clients. */
export const sender = (r: RequestRow, t: TFunction) => (!r.session ? '' : `${r.agent ? r.agent_type || t('request.subAgent') : !r.request_class || r.request_class === 'main' ? t('request.main') : r.request_class} · ${r.session.slice(0, 8)}`);
export const route = (r: RequestRow) => `${r.alias} → ${r.provider || r.target || ''}${r.model ? `/${r.model}` : ''}`;
export const took = (r: RequestRow) => (r.end_ts ? r.end_ts - r.ts : null);
/** A refusal because of the client's own limit isn't a failure of the router. */
export const wentWrong = (r: RequestRow) => !!r.outcome && r.outcome !== 'ok' && r.outcome !== 'client-limit';

/** mcp__github__search becomes github: search. */
const toolName = (name: string) => name.replace(/^mcp__([^_]+(?:_[^_]+)*)__/, '$1: ');
/** "a,b,a" as a ×2 and b. */
export function ToolNames({ tools }: { tools?: string }) {
  const counts = new Map<string, number>();
  for (const x of (tools ?? '').split(',').filter(Boolean)) counts.set(x, (counts.get(x) ?? 0) + 1);
  return counts.size ? <Group gap={4} component="span">{[...counts].map(([x, n]) => <Code key={x}>{toolName(x)}{n > 1 && ` ×${n}`}</Code>)}</Group> : <>–</>;
}
export function ToolCounts({ tools }: { tools?: Record<string, { calls: number; failed: number }> }) {
  const { t } = useTranslation();
  const list = Object.entries(tools ?? {}).sort((a, b) => b[1].calls - a[1].calls);
  return list.length ? <Group gap={4} justify="flex-end">{list.map(([x, c]) => <Code key={x}>{toolName(x)} ×{c.calls}{c.failed > 0 && <Text span inherit c="red"> {t('request.failedCount', { count: c.failed })}</Text>}</Code>)}</Group> : <>–</>;
}
export function Result({ r }: { r: RequestRow }) {
  const { t } = useTranslation();
  if (!r.outcome) return <Badge variant="light" color="blue">{t('request.running')}</Badge>;
  return <Badge variant="light" tt="none" color={r.outcome === 'ok' ? 'green' : wentWrong(r) ? 'red' : 'yellow'}>{r.outcome === 'ok' ? t('request.ok') : `${r.outcome} ${r.status ?? ''}`}</Badge>;
}

/** Stops running requests in the router and says whether there were any. */
export const stopRequests = (body: { id?: number; session?: string; agent?: string }) => attempt(async () => {
  const { stopped } = await api<{ stopped: number[] }>('requests/stop', body);
  done(stopped.length ? i18n.t('request.stopped', { count: stopped.length }) : i18n.t('request.nothingToStop'));
  reload('running');
});
