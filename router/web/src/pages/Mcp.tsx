import { Badge, Button, Stack } from '@mantine/core';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api, at, queries, reload } from '../app/api';
import { useHub, useMcp } from '../app/data';
import type { Mcp, McpServer } from '../app/types';
import { useEditor } from '../kit/EditorStack';
import { useFormat } from '../kit/format';
import { ItemList } from '../kit/ItemList';
import { runJob } from '../kit/jobs';
import { attempt, eachOf } from '../kit/notify';
import { Lead, TwoLines } from '../kit/parts';

const COLOR: Record<string, string> = { ok: 'green', failing: 'red', disabled: 'gray' };
/** What starts the server, or where it is. */
const runs = ({ config: c }: McpServer) => c.url ?? [c.command, ...(c.args ?? [])].join(' ');

export function McpList() {
  const { t } = useTranslation();
  const editor = useEditor(), fmt = useFormat(), q = useMcp(), hasBrowser = !!useHub().data?.versions['browser-view'];
  const [busy, setBusy] = useState(false), [checked, setChecked] = useState<Date>();
  const check = async () => {
    setBusy(true);
    if (await attempt(async () => queries.setQueryData(['mcp', 'mcp'], await api<Mcp>('mcp?check=true')))) setChecked(new Date());
    setBusy(false);
  };
  const act = async (rows: McpServer[], action: 'enable' | 'disable' | 'remove') => {
    // The ones already in that state are left alone.
    await eachOf(rows.filter((m) => action === 'remove' || m.enabled !== (action === 'enable')).map((m) => m.name), (n) => api(`mcp/${at(n)}/${action}`, {}));
    reload('mcp');
  };
  const noSignIn = (m: McpServer) => !m.enabled || !['http', 'sse'].includes(m.kind) || !!m.config.headers?.Authorization;
  return (
    <Stack>
      <Lead text={checked ? t('mcp.checked', { when: fmt.dateTime(checked), user: q.data?.user ?? '' }) : t('mcp.lead')} />
      <ItemList<McpServer> kind="mcp" rows={q.data?.servers} error={q.error ?? (q.data?.error ? new Error(q.data.error) : undefined)} id={(m) => m.name} empty={t('mcp.empty')}
        extras={<>
          <Button variant="light" loading={busy} onClick={() => void check()}>{t('mcp.check')}</Button>
          {hasBrowser && <Button variant="light" onClick={() => editor.open('browser', 'playwright')}>{t('mcp.watch')}</Button>}
        </>}
        onDelete={(gone) => act(gone, 'remove')}
        bulk={[{ label: t('common.enable'), onClick: (r) => void act(r, 'enable') }, { label: t('common.disable'), onClick: (r) => void act(r, 'disable') }]}
        actions={[
          { label: t('common.signIn'), hidden: noSignIn, onClick: (m) => void runJob(editor.open, { action: 'mcp-login', name: m.name }, () => void check()) },
          { label: t('mcp.log'), onClick: (m) => editor.open('mcp-log', m.name) },
          { label: t('common.enable'), hidden: (m) => m.enabled, onClick: (m) => void act([m], 'enable') },
          { label: t('common.disable'), hidden: (m) => !m.enabled, onClick: (m) => void act([m], 'disable') },
        ]}
        columns={[
          { key: 'name', title: t('f.name'), card: 'title', filter: 'text', value: (m) => m.name },
          { key: 'kind', title: t('f.type'), card: 'line', filter: 'select', value: (m) => m.kind },
          { key: 'runs', title: t('mcp.runs'), card: 'line', filter: 'text', value: runs, render: (m) => <TwoLines note={Object.keys(m.config.env ?? {}).length > 0 && t('mcp.env', { names: Object.keys(m.config.env!).join(', ') })}><span style={{ overflowWrap: 'anywhere' }}>{runs(m)}</span></TwoLines> },
          { key: 'state', title: t('f.status'), card: 'badge', filter: 'text', value: (m) => m.status, render: (m) => <TwoLines note={m.openwebui && t('mcp.openwebui', { state: m.openwebui })}><Badge variant="light" tt="none" color={COLOR[m.state] ?? 'yellow'}>{m.status}</Badge></TwoLines> },
        ]} />
    </Stack>
  );
}
