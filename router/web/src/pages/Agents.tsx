import { Badge, Button, Group, Stack } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { api, at, reload } from '../app/api';
import { useAgents } from '../app/data';
import type { Agent } from '../app/types';
import { useConfirm } from '../kit/Confirm';
import { useEditor } from '../kit/EditorStack';
import { ItemList } from '../kit/ItemList';
import { runJob } from '../kit/jobs';
import { attempt, eachOf } from '../kit/notify';
import { Lead, TwoLines } from '../kit/parts';
import { AccessSummary, useAccessText } from './AccessFields';

export function AgentList() {
  const { t } = useTranslation();
  const editor = useEditor(), confirm = useConfirm(), words = useAccessText(), q = useAgents();
  const route = (model: string) => q.data?.models.find((m) => m.name === model)?.routes_to ?? t('agent.pattern');
  const state = (a: Agent) => (a.removed ? t('agent.removed') : a.modified ? t('agent.edited') : a.shipped ? t('agent.shipped') : t('agent.yours'));
  const reset = async (a: Agent) => {
    if (!a.removed && !await confirm({ title: t('agent.resetTitle', { name: a.name }), body: t('agent.resetText'), confirmLabel: t('agent.reset'), danger: true })) return;
    if (await attempt(() => api(`agents/${at(a.name)}/reset`, {}), t('agent.restored'))) reload('agents', 'access');
  };
  return (
    <Stack>
      <Lead text={t('agent.lead')} />
      <ItemList<Agent> kind="agent" rows={q.data?.agents.filter((a) => !a.removed)} error={q.error} id={(a) => a.name} bulkEditor="agents"
        extras={<Button variant="light" title={t('provider.refreshHint')} onClick={() => void runJob(editor.open, { action: 'models-refresh' }, () => reload('hub', 'routing', 'agents'))}>{t('provider.refresh')}</Button>}
        onDelete={async (gone) => { await eachOf(gone.map((a) => a.name), (n) => api(`agents/${at(n)}/remove`, {})); reload('agents', 'access'); }}
        actions={[
          { label: t('provider.chat'), onClick: (a) => editor.open('chat', `agent:${a.name}`) },
          { label: t('common.duplicate'), onClick: (a) => editor.open('agent-copy', a.name) },
          { label: t('agent.reset'), hidden: (a) => !a.modified, onClick: (a) => void reset(a) },
        ]}
        columns={[
          { key: 'name', title: t('f.name'), card: 'title', filter: 'text', value: (a) => a.name, render: (a) => <TwoLines note={a.description}>{a.name}</TwoLines> },
          { key: 'state', title: t('agent.version'), card: 'badge', filter: 'select', value: state, render: (a) => <Badge size="sm" variant="light" color="gray" tt="none">{state(a)}</Badge> },
          { key: 'model', title: t('f.model'), card: 'line', filter: 'text', value: (a) => a.model || 'inherit', render: (a) => <TwoLines note={route(a.model || 'inherit')}>{a.model || 'inherit'}</TwoLines> },
          { key: 'access', title: t('f.access'), card: 'line', value: (a) => words(`agents:${a.name}`), render: (a) => (
            <TwoLines note={[a.tools && t('agent.only', { tools: a.tools }), a.disallowedTools && t('agent.without', { tools: a.disallowedTools })].filter(Boolean).join(' · ')}><AccessSummary id={`agents:${a.name}`} /></TwoLines>
          ) },
        ]} />
      {q.data?.agents.some((a) => a.removed) && (
        <div>
          <Lead text={t('agent.removedLead')} />
          <Group gap="xs" mt="xs">{q.data.agents.filter((a) => a.removed).map((a) => <Button key={a.name} size="compact-sm" variant="light" onClick={() => void reset(a)}>{t('agent.restore', { name: a.name })}</Button>)}</Group>
        </div>
      )}
    </Stack>
  );
}
