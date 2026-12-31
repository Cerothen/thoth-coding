import { Badge, Button, Group, Stack, Text } from '@mantine/core';
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { api, at, reload } from '../app/api';
import { useApi } from '../app/data';
import type { SessionRow } from '../app/types';
import { DataTable } from '../kit/DataTable';
import { EditorWindow, registerWindow, useEditor, type EditorProps } from '../kit/EditorStack';
import { useFormat } from '../kit/format';
import { attempt } from '../kit/notify';
import { Lead, Line, Pre, TwoLines } from '../kit/parts';
import { Wait, WaitWindow } from '../kit/Wait';
import { stopRequests, ToolCounts } from './requestParts';

const StateBadge = ({ live }: { live: boolean }) => { const { t } = useTranslation(); return <Badge variant="light" color={live ? 'green' : 'gray'}>{live ? t('session.live') : t('session.idle')}</Badge>; };

export function Sessions() {
  const { t } = useTranslation();
  const fmt = useFormat(), editor = useEditor(), q = useApi<{ sessions: SessionRow[] }>('sessions', 'sessions', { every: 15_000 });
  return (
    <Stack>
      <Lead text={t('session.lead')} />
      {q.error && !q.data ? <Wait error={q.error} /> : <DataTable<SessionRow> report="thoth-sessions" sort="-updated" loading={!q.data} rows={q.data?.sessions ?? []} id={(s) => s.id} empty={t('session.none')} openLabel={t('service.details')} onOpen={(s) => editor.open('session', s.id)} columns={[
        { key: 'title', title: t('session.first'), card: 'title', filter: 'text', value: (s) => `${s.title ?? ''} ${s.id}`, render: (s) => <TwoLines note={s.id.slice(0, 8)}>{s.title || t('session.noPrompt')}</TwoLines> },
        { key: 'state', title: t('f.status'), card: 'badge', filter: 'select', value: (s) => (s.live ? t('session.live') : t('session.idle')), render: (s) => <StateBadge live={s.live} /> },
        { key: 'started', title: t('session.started'), card: 'line', value: (s) => s.started, render: (s) => fmt.dateTime(s.started * 1000) },
        { key: 'updated', title: t('session.updated'), card: 'line', value: (s) => s.updated, render: (s) => fmt.relative(s.updated * 1000) },
        { key: 'agents', title: t('nav.agents'), card: 'line', value: (s) => s.subagents },
        { key: 'size', title: t('session.size'), value: (s) => s.size, render: (s) => fmt.bytes(s.size) },
      ]} />}
    </Stack>
  );
}

type Router = { providers?: Record<string, { requests: number; input: number; output: number; failed: number }> };
type Counts = Record<string, { calls: number; failed: number }>;
interface Event { kind: 'prompt' | 'text' | 'tool' | 'agent'; ts: number; id?: string; text?: string; model?: string; name?: string; input?: string; output?: string; done?: number; error?: boolean; live?: boolean; subagent_type?: string; description?: string; prompt?: string; agent_id?: string; stop_requested?: boolean; models?: string[]; tokens?: { input: number; output: number }; totalToolUseCount?: number; router?: Router; tools?: Counts; events?: Event[] }
interface Tree { id: string; live: boolean; compressed?: boolean; events: Event[]; tokens: { input: number; output: number }; tools: Counts; models: string[]; router: Router; other_agents: Record<string, Router>; stop_requested: boolean }

function Used({ by }: { by?: Router }) {
  const { t } = useTranslation();
  const fmt = useFormat(), list = Object.entries(by?.providers ?? {});
  if (!list.length) return t('session.noRecord');
  return list.map(([name, p]) => <div key={name}>{t('session.used', { name, requests: p.requests, in: fmt.short(p.input), out: fmt.short(p.output) })}{p.failed > 0 && <Text span inherit c="red"> {t('request.failedCount', { count: p.failed })}</Text>}</div>);
}
/** A line that opens. What somebody opened stays open while a live session goes on. */
function Fold({ first, head, children }: { first?: boolean; head: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(!!first);
  return <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}><summary style={{ cursor: 'pointer' }}>{head}</summary>{open && <Stack gap="xs" mt={6} mb="xs">{children}</Stack>}</details>;
}

function Step({ e, stop }: { e: Event; stop: (agent: string) => void }) {
  const { t } = useTranslation();
  const fmt = useFormat(), when = <Text span size="xs" c="dimmed">{fmt.dateTime(e.ts * 1000)}</Text>;
  const words = (x: ReactNode) => <Text size="sm" component="div" style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{x}</Text>;
  if (e.kind === 'prompt') return <div><Group gap="xs"><Badge size="sm" variant="light">{t('session.prompt')}</Badge>{when}</Group>{words(<b>{e.text}</b>)}</div>;
  if (e.kind === 'text') return <div><Group gap="xs">{when}<Text span size="xs" c="dimmed">{e.model}</Text></Group>{words(e.text)}</div>;
  const state = e.error ? <Badge size="sm" variant="light" color="red">{t('session.failed')}</Badge>
    : e.done ? <Badge size="sm" variant="light" color="green" tt="none">{fmt.seconds(e.done - e.ts)}</Badge>
      : <Badge size="sm" variant="light" color="blue">{e.stop_requested ? t('request.stopping') : t('request.running')}</Badge>;
  if (e.kind === 'tool') return <Fold head={<Text span size="sm">{when} <b>{e.name}</b> {state}</Text>}><Pre text={e.input ?? ''} />{e.output != null && <Pre text={e.output} />}</Fold>;
  return (
    <Fold first={!e.done} head={<Text span size="sm">{when} <b>{e.subagent_type}</b>: {e.description} {state}</Text>}>
      <Stack gap={6} maw={716}>
        <Line label={t('f.model')}>{e.models?.join(', ') || '–'}</Line>
        <Line label={t('request.tokens')}>{t('request.inOut', { in: fmt.short(e.tokens?.input), out: fmt.short(e.tokens?.output) })}</Line>
        <Line label={t('nav.providers')}><Used by={e.router} /></Line>
        <Line label={t('tabs.tools')}><ToolCounts tools={e.tools} /></Line>
      </Stack>
      {!e.done && e.agent_id && <Group><Button size="compact-sm" variant="light" color="red" onClick={() => stop(e.agent_id!)}>{t('session.stopAgent')}</Button></Group>}
      <Text size="sm" fw={600}>{t('session.task')}</Text><Pre text={e.prompt ?? ''} />
      <Steps events={e.events ?? []} stop={stop} />
      {e.output != null && <><Text size="sm" fw={600}>{t('session.result')}</Text><Pre text={e.output} /></>}
    </Fold>
  );
}
const Steps = ({ events, stop }: { events: Event[]; stop: (agent: string) => void }) => <Stack gap="sm" className="ui-tree">{events.map((e, i) => <Step key={e.id ?? i} e={e} stop={stop} />)}</Stack>;

/** What happened in one Claude Code session, with its sub-agents. */
function SessionWindow({ id }: EditorProps) {
  const { t } = useTranslation();
  const [live, setLive] = useState(true), q = useApi<Tree>('session', `sessions/${at(id!)}`, { every: live && 3000 }), d = q.data;
  const fmt = useFormat(), title = t('session.one', { id: id!.slice(0, 8) });
  if (d && d.live !== live) setLive(d.live);
  if (!d) return <WaitWindow title={title} error={q.error} />;
  const tell = (action: 'stop' | 'resume', agent?: string) => attempt(() => api(`sessions/${at(id!)}/${action}`, agent ? { agent } : {}));
  const stop = async (agent?: string) => {
    // The session is told not to go on, then the answer it is waiting for is cut off.
    if (await tell('stop', agent)) await stopRequests({ session: id!, agent });
    reload('session');
  };
  return (
    <EditorWindow title={title} footer={<Group gap="xs">
      <Button variant="light" color="red" onClick={() => void stop()}>{t('session.stop')}</Button>
      {d.stop_requested && <Button variant="light" onClick={() => void tell('resume').then(() => reload('session'))}>{t('session.resume')}</Button>}
    </Group>}>
      <Stack>
        <Stack gap={6} maw={716}>
          <Line label={t('f.status')}><StateBadge live={d.live} />{d.stop_requested && <Badge ml={4} variant="light" color="yellow">{t('request.stopping')}</Badge>}</Line>
          <Line label={t('f.model')}>{d.models.join(', ') || '–'}</Line>
          <Line label={t('request.tokens')}>{t('request.inOut', { in: fmt.short(d.tokens.input), out: fmt.short(d.tokens.output) })}</Line>
          <Line label={t('nav.providers')}><Used by={d.router} /></Line>
          <Line label={t('tabs.tools')}><ToolCounts tools={d.tools} /></Line>
          {Object.entries(d.other_agents).map(([a, r]) => <Line key={a} label={t('session.other', { id: a.slice(0, 8) })}><Used by={r} /></Line>)}
        </Stack>
        <Steps events={d.events} stop={(a) => void stop(a)} />
      </Stack>
    </EditorWindow>
  );
}
registerWindow('session', SessionWindow, true);
