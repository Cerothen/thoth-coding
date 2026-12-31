import { Alert, Button, Group, Select, SimpleGrid, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { api, reload } from '../app/api';
import { EVERY_CLIENT, useThothMcp } from '../app/data';
import type { AreaModes, ThothMcp } from '../app/types';
import { useConfirm } from '../kit/Confirm';
import { EditorWindow, registerEditor, type EditorProps } from '../kit/EditorStack';
import { ItemList } from '../kit/ItemList';
import { attempt } from '../kit/notify';
import { Lead, Rich } from '../kit/parts';
import { useDraft } from '../kit/useDraft';
import { WaitWindow } from '../kit/Wait';
import { INHERIT, KEEP } from './access';

const entry = (d: ThothMcp, client: string): AreaModes => (client === EVERY_CLIENT ? d.access.defaults : d.access.clients[client] ?? {});
/** The same change for one or more clients. */
export async function saveAreas(d: ThothMcp, clients: string[], areas: AreaModes) {
  const body = structuredClone(d.access), change = Object.fromEntries(Object.entries(areas).filter(([, m]) => m !== KEEP));
  for (const c of clients) Object.assign(c === EVERY_CLIENT ? body.defaults : (body.clients[c] ??= {}), change);
  await api('thoth-mcp/access', body);
  reload('thothmcp');
}

export function AreaFields({ d, clients, value, onChange, several }: { d: ThothMcp; clients: string[]; value: AreaModes; onChange: (v: AreaModes) => void; several?: boolean }) {
  const { t } = useTranslation();
  const choices = [...(several ? [{ value: KEEP, label: t('bulk.keep') }] : []), ...(clients.includes(EVERY_CLIENT) ? [] : [{ value: INHERIT, label: t('thothMcp.asEveryone') }]), ...d.modes.map((m) => ({ value: m, label: m }))];
  const writes = (area: string) => d.tools.filter((x) => x.area === area && x.mode === 'write').map((x) => x.name).join(', ');
  return (
    <SimpleGrid cols={{ base: 1, sm: 2 }}>
      {d.areas.map((a) => <Select key={a.area} label={a.area} description={writes(a.area) ? t('thothMcp.writes', { what: a.description, tools: writes(a.area) }) : a.description} allowDeselect={false} data={choices} value={value[a.area] ?? KEEP} onChange={(v) => onChange({ ...value, [a.area]: v ?? KEEP })} />)}
    </SimpleGrid>
  );
}

function Form({ all, ...p }: EditorProps & { all: ThothMcp }) {
  const { t } = useTranslation();
  const own = entry(all, p.id!);
  const { d, set, window } = useDraft({ ...p }, { areas: Object.fromEntries(all.areas.map((a) => [a.area, own[a.area] ?? INHERIT])) as AreaModes }, {
    title: t('thothMcp.of', { name: p.id === EVERY_CLIENT ? t('access.everyone') : p.id }), save: (x) => saveAreas(all, [p.id!], x.areas),
  });
  return <EditorWindow {...window}><Stack gap="sm"><AreaFields clients={[p.id!]} d={all} value={d.areas} onChange={(areas) => set({ areas })} /><Text size="xs" c="dimmed">{t('thothMcp.when')}</Text></Stack></EditorWindow>;
}
registerEditor('thothmcp', (p) => {
  const q = useThothMcp();
  return q.data ? <Form {...p} all={q.data} /> : <WaitWindow title={p.id!} error={q.error} />;
});

/** What each client may read and change through thoth's own MCP server. */
export function ThothMcpList() {
  const { t } = useTranslation();
  const confirm = useConfirm(), q = useThothMcp(), d = q.data, reg = d?.registration, fine = reg?.registered && reg.key_ok;
  const name = (c: string) => (c === EVERY_CLIENT ? t('access.everyone') : c);
  const modes = (c: string) => d!.modes.map((m) => [m, d!.areas.map((a) => a.area).filter((a) => entry(d!, c)[a] === m)] as const).filter(([, a]) => a.length).map(([m, a]) => `**${m}** ${a.join(', ')}`).join(' · ') || t('thothMcp.asEveryone');
  const readOnly = async () => {
    if (!d || !await confirm({ title: t('thothMcp.readOnlyTitle'), body: t('thothMcp.readOnlyText'), confirmLabel: t('thothMcp.readOnly'), danger: true })) return;
    await attempt(() => api('thoth-mcp/access', { defaults: Object.fromEntries(d.areas.map((a) => [a.area, 'read'])), clients: {} }), t('common.saved'));
    reload('thothmcp');
  };
  return (
    <Stack>
      <Lead text={t('thothMcp.lead')} />
      {d && (
        <Alert color={fine ? 'green' : 'orange'} variant="light">
          <Group justify="space-between">
            <Text size="sm" component="div"><Rich text={fine ? t('thothMcp.registered', { user: reg.user, url: reg.url }) : t('thothMcp.unusable', { why: reg?.problem ?? t('thothMcp.notRegistered') })} /></Text>
            <Button size="compact-sm" variant="light" onClick={() => void attempt(() => api('thoth-mcp/register', {}), t('common.done')).then(() => reload('thothmcp', 'mcp'))}>{reg?.registered ? t('thothMcp.again') : t('thothMcp.register')}</Button>
          </Group>
        </Alert>
      )}
      <ItemList<string> kind="thothmcp" mayCreate={false} rows={d && [EVERY_CLIENT, ...d.clients]} error={q.error} id={(c) => c} name={name} bulkEditor="thothmcps"
        extras={<Button variant="light" onClick={() => void readOnly()}>{t('thothMcp.readOnly')}</Button>}
        columns={[
          { key: 'name', title: t('f.client'), card: 'title', filter: 'text', value: (c) => (c === EVERY_CLIENT ? '' : c), render: name },
          { key: 'access', title: t('f.access'), card: 'line', noSort: true, value: modes, render: (c) => <Rich text={modes(c)} /> },
        ]} />
    </Stack>
  );
}
