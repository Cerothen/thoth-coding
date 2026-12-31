import { Alert, Button, Card, Group, SimpleGrid, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { useApi } from '../app/data';
import { useEditor } from '../kit/EditorStack';
import { useFormat } from '../kit/format';
import { Bar, Lead, Line } from '../kit/parts';
import { Wait } from '../kit/Wait';

interface Limit { name: string; type: string; requests_24h: number; observed_at?: string; note?: string; windows?: { label: string; used_percent: number | null; status: string; resets_at?: string }[]; credits?: { unlimited?: boolean; balance?: string }; prepaid?: { remaining: number; loaded: number; spent: number; since: string; estimate?: boolean }; cost?: { month: number; last_24h: number; price_in: number; price_out: number } }

/** What is left of each subscription and balance. */
export function Limits() {
  const { t } = useTranslation();
  const fmt = useFormat(), editor = useEditor(), q = useApi<{ providers: Limit[] }>('limits', 'usage', { every: 300_000 });
  const color = (used: number, status: string) => (used >= 90 || /reject|reached/.test(status) ? 'red' : used >= 70 || /warning/.test(status) ? 'yellow' : 'green');
  return (
    <Stack>
      <Lead text={t('limits.lead')} />
      <Group gap="xs"><Button variant="light" loading={q.isFetching} onClick={() => void q.refetch()}>{t('common.refresh')}</Button>{q.dataUpdatedAt > 0 && <Text size="sm" c="dimmed">{t('limits.checked', { when: fmt.relative(q.dataUpdatedAt) })}</Text>}</Group>
      {q.error && q.data && <Alert color="orange">{t('common.stale')}</Alert>}
      {!q.data ? <Wait error={q.error} /> : q.data.providers.length === 0 ? <Text size="sm" c="dimmed">{t('provider.empty')}</Text> : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>{q.data.providers.map((u) => (
          <Card key={u.name} withBorder><Stack gap={6}>
            <Group justify="space-between" wrap="nowrap"><Text fw={600}>{u.name}</Text><Button size="compact-xs" variant="light" onClick={() => editor.open('provider', u.name)}>{t('common.edit')}</Button></Group>
            {(u.windows ?? []).map((w) => {
              const used = w.used_percent ?? 0, left = w.used_percent === null ? w.status : t('limits.left', { n: Math.max(0, 100 - used).toFixed(0) });
              return <div key={w.label}><Line label={w.label}>{left}</Line><Bar label={`${w.label}: ${left}`} full={100} parts={[{ value: used, color: color(used, w.status) }]} />{w.resets_at && <Text size="xs" c="dimmed">{t('limits.resets', { when: fmt.dateTime(w.resets_at) })}</Text>}</div>;
            })}
            {u.credits && <Line label={t('limits.credits')}>{u.credits.unlimited ? t('limits.unlimited') : u.credits.balance ?? '0'}</Line>}
            {u.prepaid && <div><Line label={t('f.prepaid')}>{t('limits.of', { n: fmt.money(u.prepaid.remaining), all: fmt.money(u.prepaid.loaded) })}</Line><Text size="xs" c="dimmed">{t('limits.spent', { n: fmt.money(u.prepaid.spent), when: fmt.date(u.prepaid.since) })} {u.prepaid.estimate ? t('limits.setPrices') : t('limits.estimated')}</Text></div>}
            {u.cost && <><Line label={t('limits.month')}>{fmt.money(u.cost.month)}</Line><Line label={t('limits.day')}>{fmt.money(u.cost.last_24h)}</Line><Text size="xs" c="dimmed">{t('limits.prices', { in: u.cost.price_in, out: u.cost.price_out })}</Text></>}
            {!u.windows?.length && !u.credits && !u.prepaid && !u.cost && <Text size="sm" c="dimmed">{u.note || t('limits.none')}</Text>}
            <Text size="xs" c="dimmed">{t('limits.requests', { count: u.requests_24h })}{u.observed_at && ` ${t('limits.seen', { when: fmt.relative(u.observed_at) })}`}</Text>
          </Stack></Card>
        ))}</SimpleGrid>
      )}
    </Stack>
  );
}
