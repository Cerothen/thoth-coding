import { Badge, Button, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { reload } from '../app/api';
import { useHub, useUses } from '../app/data';
import type { Provider, State } from '../app/types';
import { useEditor } from '../kit/EditorStack';
import { useFormat } from '../kit/format';
import { ItemList } from '../kit/ItemList';
import { runJob } from '../kit/jobs';
import { Details, TwoLines } from '../kit/parts';

const COLOR: Record<State, string> = { ok: 'green', expiring: 'orange', failing: 'red', disabled: 'gray', unchecked: 'gray' };
const after = () => reload('hub', 'routing', 'agents', 'limits');

export function ProviderList() {
  const { t } = useTranslation();
  const editor = useEditor(), uses = useUses(), fmt = useFormat(), q = useHub(), checked = q.data?.credentials.checked_at;
  const run = (body: { action: string } & Record<string, unknown>) => void runJob(editor.open, body, after);
  const ill = (p: Provider) => p.state === 'failing' || p.state === 'expiring';
  const job = (action: string, label: string, hidden?: (p: Provider) => boolean) => ({ label, hidden, onClick: (p: Provider) => run({ action, name: p.name }) });
  return (
    <>
      <ItemList<Provider> kind="provider" rows={q.data?.credentials.providers} error={q.data ? undefined : q.error} id={(p) => p.name} uses={(p) => uses('provider', p.name)}
        empty={t('provider.empty')} bulkEditor="providers"
        extras={<Button variant="light" title={t('provider.refreshHint')} onClick={() => run({ action: 'models-refresh' })}>{t('provider.refresh')}</Button>}
        onDelete={(gone) => runJob(editor.open, gone.length === 1 ? { action: 'remove', name: gone[0].name } : { action: 'bulk', items: gone.map((p) => ({ action: 'remove', name: p.name })) }, after)}
        quick={(p) => (ill(p) ? job('reauth', t('provider.reauth')) : undefined)}
        bulk={[
          { label: t('provider.test'), onClick: (r) => run({ action: 'bulk', items: r.map((p) => ({ action: 'test', name: p.name })) }) },
          { label: t('provider.refresh'), onClick: (r) => run({ action: 'models-refresh', names: r.map((p) => p.name) }) },
        ]}
        actions={[
          { label: t('provider.chat'), hidden: (p) => !p.enabled, onClick: (p) => editor.open('chat', `provider:${p.name}`) },
          job('test', t('provider.test')),
          { label: t('provider.models'), onClick: (p) => editor.open('models', p.name) },
          job('reauth', t('provider.reauth'), ill),
          { label: t('provider.browserLogin'), hidden: (p) => p.type !== 'gemini-web', onClick: (p) => editor.open('browser-login', p.name, after) },
          job('cookie-refresh', t('provider.cookies'), (p) => p.type !== 'gemini-web'),
          job('enable', t('common.enable'), (p) => p.enabled),
          job('disable', t('common.disable'), (p) => !p.enabled),
        ]}
        columns={[
          { key: 'name', title: t('f.name'), card: 'title', filter: 'text', value: (p) => p.name },
          { key: 'type', title: t('f.type'), card: 'line', filter: 'select', value: (p) => p.type },
          { key: 'state', title: t('f.status'), card: 'badge', filter: 'select', value: (p) => t(`state.${p.state}`), render: (p) => <Badge variant="light" color={COLOR[p.state]}>{t(`state.${p.state}`)}</Badge> },
          { key: 'checked', title: t('provider.lastOk'), card: 'line', value: (p) => p.last_ok ?? '', render: (p) => (
            <TwoLines note={(p.expires_at || p.cookie_age) && t('provider.expires', { when: p.expires_at || p.cookie_age })}>{p.last_ok || '–'}{p.last_error && <Details text={p.last_error} />}</TwoLines>
          ) },
          { key: 'tier', title: t('f.tier'), card: 'line', value: (p) => p.tier * 1e6 - p.weight, render: (p) => (p.weight ? t('provider.tierWeight', { tier: p.tier, weight: p.weight }) : p.tier) },
        ]} />
      <Text size="xs" c="dimmed">{checked ? t('provider.checked', { when: fmt.dateTime(checked) }) : t('provider.unchecked')}</Text>
    </>
  );
}
