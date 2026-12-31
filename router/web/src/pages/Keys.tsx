import { Alert, Badge, Button, Card, Group, Stack, Text, TextInput, Title } from '@mantine/core';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api, at, reload } from '../app/api';
import { useKeys } from '../app/data';
import { useConfirm } from '../kit/Confirm';
import { DataTable } from '../kit/DataTable';
import { attempt, copy, eachOf, nameList } from '../kit/notify';
import { Option } from '../kit/Option';
import { Lead } from '../kit/parts';
import { Wait } from '../kit/Wait';
import type { RouterKey } from '../app/types';

/** The keys that programs use to reach the router: one for each. */
export function Keys() {
  const { t } = useTranslation();
  const confirm = useConfirm(), [shown, setShown] = useState(false), q = useKeys(shown);
  const [name, setName] = useState(''), [left, setLeft] = useState(false), [made, setMade] = useState<{ client: string; key: string }>();
  const wrong = !/^[a-z0-9][a-z0-9-]*$/.test(name.trim());
  const create = async () => {
    setLeft(true);
    if (wrong) return;
    if (await attempt(async () => setMade(await api('keys', { client: name.trim() })), t('common.saved'))) { setName(''); setLeft(false); reload('keys', 'thothmcp'); }
  };
  const remove = async (rows: RouterKey[]) => {
    const gone = rows.filter((k) => !k.builtin).map((k) => k.client);
    if (!gone.length || !await confirm({ title: t('client.deleteKey', { count: gone.length }), body: `${nameList(gone)}. ${t('client.deleteKeyHint')}`, confirmLabel: t('common.delete'), danger: true })) return;
    await eachOf(gone, (c) => api(`keys/${at(c)}/remove`, {}));
    reload('keys', 'thothmcp');
  };
  return (
    <Stack>
      <Lead text={t('client.keysLead')} />
      <Option id="new-key"><Card withBorder maw={716}>
        <Title order={5} mb="xs">{t('f.newKey')}</Title>
        <form onSubmit={(e) => { e.preventDefault(); void create(); }}><Group gap="xs" align="flex-start">
          <TextInput flex="1 1 200px" aria-label={t('f.client')} placeholder={'my-laptop'} value={name} error={left && name && wrong ? t('err.slug') : undefined} onBlur={() => setLeft(true)} onChange={(e) => setName(e.currentTarget.value)} />
          <Button type="submit" disabled={!name.trim()}>{t('client.create')}</Button>
        </Group></form>
        {made && <Alert mt="sm" color="green" title={t('client.keyFor', { name: made.client })} withCloseButton closeButtonLabel={t('common.close')} onClose={() => setMade(undefined)}><Group gap="xs"><Text size="sm" ff="monospace" style={{ overflowWrap: 'anywhere' }}>{made.key}</Text><Button size="compact-sm" variant="light" onClick={() => void copy(made.key)}>{t('common.copy')}</Button></Group></Alert>}
      </Card></Option>
      <Group><Button variant="light" onClick={() => setShown(!shown)}>{shown ? t('client.hideKeys') : t('client.showKeys')}</Button></Group>
      {q.error ? <Wait error={q.error} /> : <DataTable<RouterKey> rows={q.data?.keys ?? []} loading={!q.data} id={(k) => k.client} onBulkDelete={(r) => void remove(r)}
        actions={[{ label: t('common.copy'), hidden: () => !shown, onClick: (k) => void copy(k.key) }, { label: t('common.delete'), color: 'red', hidden: (k) => k.builtin, onClick: (k) => void remove([k]) }]}
        columns={[
          { key: 'client', title: t('f.client'), card: 'title', filter: 'text', value: (k) => k.client },
          { key: 'kind', title: t('f.type'), card: 'badge', filter: 'select', value: (k) => (k.builtin ? t('client.builtin') : t('client.own')), render: (k) => <Badge size="sm" variant="light" color="gray" tt="none">{k.builtin ? t('client.builtin') : t('client.own')}</Badge> },
          { key: 'key', title: t('client.key'), card: 'line', noSort: true, value: (k) => k.key, render: (k) => <Text size="sm" ff="monospace" span style={{ overflowWrap: 'anywhere' }}>{k.key}</Text> },
        ]} />}
    </Stack>
  );
}
