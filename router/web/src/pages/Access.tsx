import { Badge, Button, Stack } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { api, queries } from '../app/api';
import { useAccess } from '../app/data';
import type { AccessEntry } from '../app/types';
import { useConfirm } from '../kit/Confirm';
import { ItemList } from '../kit/ItemList';
import { attempt } from '../kit/notify';
import { Lead } from '../kit/parts';
import { INHERIT, saveAccess } from './access';
import { AccessSummary, useAccessText } from './AccessFields';

interface Row { id: string; name: string; who: string; order: number }

export function AccessList() {
  const { t } = useTranslation();
  const confirm = useConfirm(), words = useAccessText(), q = useAccess(), d = q.data;
  const known = new Set(d?.agents.map((a) => a.name));
  const rows: Row[] | undefined = d && [
    { id: 'default:', name: t('access.everyone'), who: t('access.everyoneHint') },
    { id: `models:${d.coordinator}`, name: d.coordinator, who: t('access.coordinator') },
    ...Object.keys(d.settings.models).filter((m) => m !== d.coordinator).map((m) => ({ id: `models:${m}`, name: m, who: t('f.model') })),
    ...Object.keys(d.settings.agents).filter((a) => !known.has(a)).map((a) => ({ id: `agents:${a}`, name: a, who: t('access.oldAgent') })),
  ].map((r, order) => ({ ...r, order }));
  const reset = async () => {
    if (!await confirm({ title: t('access.resetTitle'), body: t('access.resetText'), confirmLabel: t('access.reset'), danger: true })) return;
    await attempt(async () => queries.setQueryData(['access', 'tool-access'], await api('tool-access', { reset: true })), t('common.saved'));
  };
  const empty: AccessEntry = { ...Object.fromEntries((d?.areas ?? []).map((a) => [a.area, INHERIT])), rules: {} };
  return (
    <Stack>
      <Lead text={t('access.lead')} />
      <ItemList<Row> kind="access" rows={rows} error={q.error} id={(r) => r.id} name={(r) => r.name} bulkEditor="accesses" keep={(r) => r.id === 'default:'}
        extras={<Button variant="light" disabled={!d?.customised} title={d?.customised ? undefined : t('access.isDefault')} onClick={() => void reset()}>{t('access.reset')}</Button>}
        onDelete={(gone) => attempt(() => saveAccess(gone.map((r) => [r.id, empty])), t('common.saved'))}
        columns={[
          { key: 'name', title: t('f.name'), card: 'title', filter: 'text', value: (r) => (r.order === 0 ? '' : r.name), render: (r) => r.name },
          { key: 'who', title: t('access.who'), card: 'line', filter: 'select', value: (r) => r.who, render: (r) => <Badge size="sm" variant="light" color="gray" tt="none">{r.who}</Badge> },
          { key: 'access', title: t('f.access'), card: 'line', value: (r) => words(r.id), render: (r) => <AccessSummary id={r.id} /> },
        ]} />
    </Stack>
  );
}
