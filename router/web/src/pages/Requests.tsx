import { Badge, Button, Group, Select, Stack, Text } from '@mantine/core';
import { useInfiniteQuery } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api, at } from '../app/api';
import { useApi } from '../app/data';
import type { RequestRow } from '../app/types';
import { DataTable, type Column } from '../kit/DataTable';
import { EditorWindow, registerWindow, useEditor, type EditorProps } from '../kit/EditorStack';
import { useFormat } from '../kit/format';
import { Lead, Line, Pre, TwoLines } from '../kit/parts';
import { Wait, WaitWindow } from '../kit/Wait';
import { SpeedLines, useSpeed } from './speedParts';
import { Result, route, sender, ToolNames, took, wentWrong } from './requestParts';

const PAGE = 100;
interface Prompt { id: string; head: RequestRow; rows: RequestRow[] }
/**
 * One line for each prompt: the requests of the main session for it and those of the sub-agents it
 * started. A sub-agent's request without a prompt id joins the latest prompt of its session.
 */
export function byPrompt(rows: RequestRow[]): Prompt[] {
  const groups: RequestRow[][] = [], known = new Map<string, RequestRow[]>(), latest = new Map<string, RequestRow[]>();
  for (const r of [...rows].sort((a, b) => a.id - b.id)) {
    const key = r.session && r.prompt_id ? `${r.session}|${r.prompt_id}` : '';
    let group = key ? known.get(key) : undefined;
    if (!group && r.session && r.agent) group = latest.get(r.session);
    if (!group) groups.push(group = []);
    if (key && !known.has(key)) known.set(key, group);
    if (r.session && !r.agent) latest.set(r.session, group);
    group.push(r);
  }
  return groups.map((g) => ({ id: g.map((r) => r.id).join(','), rows: g, head: g.find((r) => !r.agent) ?? g[0] }));
}
const sum = (rows: RequestRow[], k: 'input_tokens' | 'output_tokens') => rows.reduce((n, r) => n + (r[k] ?? 0), 0);

const oldestOf = (rows: RequestRow[]) => (rows.length ? Math.floor(Math.min(...rows.map((r) => r.ts))) : undefined);

/** The columns that requests and prompts share. */
function useColumns<T>(rows: (x: T) => RequestRow[], head: (x: T) => RequestRow, oldest?: number): Column<T>[] {
  const { t } = useTranslation();
  const fmt = useFormat(), { rate } = useSpeed();
  const speeds = useApi<{ speeds: Record<string, number> }>('performance', `performance/speeds?since=${oldest}`, { enabled: !!oldest }).data?.speeds ?? {};
  /** The mean of the requests whose speed is known. */
  const speed = (x: T) => { const known = rows(x).map((r) => speeds[r.id]).filter(Boolean); return known.length ? Math.round((10 * known.reduce((a, b) => a + b, 0)) / known.length) / 10 : null; };
  const time = (x: T) => { const all = rows(x); return Math.max(...all.map((r) => r.end_ts ?? r.ts)) - Math.min(...all.map((r) => r.ts)); };
  const bad = (x: T) => rows(x).filter(wentWrong).length;
  return [
    { key: 'when', title: t('request.when'), card: 'line', value: (x) => Math.min(...rows(x).map((r) => r.ts)), render: (x) => <span style={{ whiteSpace: 'nowrap' }}>{fmt.dateTime(Math.min(...rows(x).map((r) => r.ts)) * 1000)}</span> },
    { key: 'client', title: t('f.client'), card: 'line', filter: 'text', value: (x) => `${head(x).client} ${sender(head(x), t)}`, render: (x) => <TwoLines note={sender(head(x), t)}>{head(x).client}</TwoLines> },
    { key: 'route', title: t('request.route'), card: 'line', filter: 'text', value: (x) => route(head(x)), render: (x) => <Text size="sm" style={{ overflowWrap: 'anywhere' }}>{route(head(x))}{head(x).escalated && <Badge size="xs" ml={4} variant="light" color="yellow">{t('request.escalated')}</Badge>}</Text> },
    { key: 'result', title: t('request.result'), card: 'badge', value: (x) => (bad(x) ? t('request.failedCount', { count: bad(x) }) : head(x).outcome ?? ''), render: (x) => (rows(x).length > 1 && bad(x) ? <Badge variant="light" color="red">{t('request.failedCount', { count: bad(x) })}</Badge> : <Result r={head(x)} />) },
    { key: 'tokens', title: t('request.tokens'), card: 'line', value: (x) => sum(rows(x), 'input_tokens') + sum(rows(x), 'output_tokens'), render: (x) => t('request.inOut', { in: fmt.short(sum(rows(x), 'input_tokens')), out: fmt.short(sum(rows(x), 'output_tokens')) }) },
    { key: 'time', title: t('request.time'), card: 'line', value: time, render: (x) => fmt.seconds(time(x)) },
    { key: 'rate', title: t('perf.rate'), card: 'line', value: speed, render: (x) => rate(speed(x)) },
    { key: 'tools', title: t('tabs.tools'), noSort: true, value: (x) => rows(x).map((r) => r.tools).filter(Boolean).join(','), render: (x) => <ToolNames tools={rows(x).map((r) => r.tools).filter(Boolean).join(',')} /> },
  ];
}
const Words = ({ text }: { text?: string }) => <Text size="sm" lineClamp={2} component="div" style={{ minWidth: 160, overflowWrap: 'anywhere' }}>{text || '–'}</Text>;

export function Requests() {
  const { t } = useTranslation();
  const editor = useEditor(), [client, setClient] = useState<string | null>(null);
  const q = useInfiniteQuery({
    queryKey: ['requests', client], initialPageParam: 0,
    queryFn: ({ pageParam, signal }) => api<{ rows: RequestRow[] }>(`requests?limit=${PAGE}${client ? `&client=${at(client)}` : ''}${pageParam ? `&before=${pageParam}` : ''}`, undefined, signal),
    getNextPageParam: (last) => (last.rows.length < PAGE ? undefined : last.rows[last.rows.length - 1].id),
  });
  const keys = useApi<{ keys: { client: string }[] }>('keys', 'keys');
  const prompts = useMemo(() => byPrompt(q.data?.pages.flatMap((p) => p.rows) ?? []), [q.data]);
  const shared = useColumns<Prompt>((p) => p.rows, (p) => p.head, oldestOf(prompts.flatMap((p) => p.rows)));
  return (
    <Stack>
      <Lead text={t('request.lead')} />
      <Group align="flex-end" className="ui-row">
        <Select label={t('f.client')} w={200} clearable placeholder={t('request.everyone')} value={client} onChange={setClient} data={(keys.data?.keys ?? []).map((k) => k.client)} />
        <Button variant="light" loading={q.isFetching && !q.isFetchingNextPage} onClick={() => void q.refetch()}>{t('common.refresh')}</Button>
      </Group>
      {q.error ? <Wait error={q.error} /> : (
        <DataTable<Prompt> report="thoth-requests" sort="-when" loading={q.isLoading} rows={prompts} id={(p) => p.id} empty={t('request.none')} openLabel={t('service.details')}
          onOpen={(p) => (p.rows.length > 1 ? editor.open('prompt', p.id) : editor.open('request', p.id))}
          columns={[
            { key: 'preview', title: t('request.message'), card: 'title', filter: 'text', noSort: true, value: (p) => p.head.preview, render: (p) => <TwoLines note={p.rows.length > 1 ? [t('request.count', { count: p.rows.length }), ...new Set(p.rows.filter((r) => r.agent).map((r) => r.agent_type || t('request.subAgent')))].join(', ') : undefined}><Words text={p.head.preview} /></TwoLines> },
            ...shared,
          ]} />
      )}
      {q.hasNextPage && <Group justify="center"><Button variant="light" loading={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>{t('request.older')}</Button></Group>}
    </Stack>
  );
}

/** All requests of one prompt. Its id is theirs, with commas. */
function PromptWindow({ id }: EditorProps) {
  const { t } = useTranslation();
  const editor = useEditor(), ids = id!.split(',').map(Number);
  // They lie close together, but other requests can be in between.
  const q = useApi<{ rows: RequestRow[] }>('requests', `requests?limit=500&before=${Math.max(...ids) + 1}`);
  const rows = q.data?.rows.filter((r) => ids.includes(r.id)) ?? [], shared = useColumns<RequestRow>((r) => [r], (r) => r, oldestOf(rows));
  return (
    <EditorWindow title={t('request.prompt', { id: ids[0] })}>
      {!q.data ? <Wait error={q.error} /> : (
        <Stack>
          <Pre max={120} text={(rows.find((r) => !r.agent) ?? rows[0])?.preview ?? '–'} />
          <DataTable<RequestRow> report={`thoth-prompt-${ids[0]}`} sort="id" rows={rows} id={(r) => String(r.id)} onOpen={(r) => editor.open('request', String(r.id))} openLabel={t('service.details')}
            columns={[{ key: 'id', title: t('request.number'), card: 'title', value: (r) => r.id }, ...shared]} />
        </Stack>
      )}
    </EditorWindow>
  );
}
registerWindow('prompt', PromptWindow, true);

function RequestWindow({ id }: EditorProps) {
  const { t } = useTranslation();
  const fmt = useFormat(), editor = useEditor(), q = useApi<RequestRow>('requests', `requests/${id}`), r = q.data, title = t('request.one', { id }), time = r && took(r);
  if (!r) return <WaitWindow title={title} error={q.error} />;
  return (
    <EditorWindow title={title} footer={r.session && <Button variant="light" onClick={() => editor.open('session', r.session!)}>{t('session.open')}</Button>}>
      <Stack>
        <Stack gap={6} maw={716}>
          <Line label={t('request.result')}><Result r={r} /></Line>
          <Line label={t('request.when')}>{fmt.dateTime(r.ts * 1000)}</Line>
          {time !== null && time !== undefined && <Line label={t('request.time')}>{fmt.seconds(time)}</Line>}
          <Line label={t('f.client')}>{[r.client, sender(r, t)].filter(Boolean).join(' · ')}</Line>
          <Line label={t('request.route')}>{route(r)}</Line>
          <Line label={t('request.tokens')}>{t('request.inOut', { in: fmt.number(r.input_tokens ?? 0), out: fmt.number(r.output_tokens ?? 0) })}</Line>
          <Line label={t('tabs.tools')}><ToolNames tools={r.tools} /></Line>
          <SpeedLines r={r} />
        </Stack>
        <div><Text size="sm" fw={600} mb={4}>{t('request.message')}</Text><Pre max={400} text={r.prompt || '–'} /></div>
        <div><Text size="sm" fw={600} mb={4}>{t('request.reply')}</Text><Pre max={400} text={r.reply || '–'} /></div>
      </Stack>
    </EditorWindow>
  );
}
registerWindow('request', RequestWindow, true);
