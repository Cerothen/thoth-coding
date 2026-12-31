import { Badge, Group, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { reload } from '../app/api';
import { useHub, useRouting, useUses } from '../app/data';
import type { AliasSettings } from '../app/types';
import { useEditor } from '../kit/EditorStack';
import { ItemList } from '../kit/ItemList';
import { runJob } from '../kit/jobs';
import { Lead, TwoLines } from '../kit/parts';

export function AliasList() {
  const { t } = useTranslation();
  const editor = useEditor(), uses = useUses(), q = useRouting(), live = useHub().data?.aliases;
  /** What the router really tries now; an alias without an order of its own gets one from the tiers. */
  const chain = (a: AliasSettings) => live?.find((x) => x.name === a.name)?.targets ?? a.targets.map((x) => `${x.provider}/${x.model}`);
  return (
    <Stack>
      <Lead text={t('alias.lead')} />
      <ItemList<AliasSettings> kind="alias" rows={q.data?.editor.aliases} error={q.error} id={(a) => a.name} uses={(a) => uses('alias', a.name)} bulkEditor="aliases" keep={(a) => a.default}
        onDelete={(gone) => runJob(editor.open, { action: 'bulk', items: gone.map((a) => ({ action: 'alias-remove', alias: a.name })) }, () => reload('hub', 'routing', 'agents'))}
        actions={[{ label: t('common.duplicate'), onClick: (a) => editor.open('alias-copy', a.name) }]}
        columns={[
          { key: 'name', title: t('f.name'), card: 'title', filter: 'text', value: (a) => a.name, render: (a) => <TwoLines note={a.description}><Group gap={6}>{a.name}{a.default && <Badge size="sm" variant="light" color="gray" tt="none">{t('alias.default')}</Badge>}</Group></TwoLines> },
          { key: 'targets', title: t('alias.chain'), card: 'line', filter: 'text', noSort: true, value: (a) => chain(a).join(' → '), render: (a) => (
            <TwoLines note={a.escalate_to && t('alias.escalates', { name: a.escalate_to })}>{chain(a).join(' → ') || <Text size="sm" c="red" span>{t('alias.noTarget')}</Text>}</TwoLines>
          ) },
        ]} />
    </Stack>
  );
}
