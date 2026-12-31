import { Alert, SimpleGrid, Stack, Textarea, TextInput } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { api, at, reload } from '../app/api';
import { useAccess, useAgents } from '../app/data';
import type { Access, Agent, Agents } from '../app/types';
import { info } from '../help/help';
import { EditorWindow, registerEditor, registerWindow, type EditorProps } from '../kit/EditorStack';
import { FormTabs } from '../kit/FormTabs';
import { PickLink } from '../kit/Links';
import { Option } from '../kit/Option';
import { CodeArea } from '../kit/parts';
import { useDraft } from '../kit/useDraft';
import { WaitWindow } from '../kit/Wait';
import { changesOf, draftOf, saveAccess } from './access';
import { AccessFields } from './AccessFields';

const BLANK: Agent = { name: '', description: '', model: 'thoth-single-file', tools: '', disallowedTools: '', prompt: '' };
const FIELDS = ['name', 'description', 'model', 'tools', 'disallowedTools', 'prompt'] as const;

function AgentForm({ from, all, access, ...p }: EditorProps & { from: Agent; all: Agents; access: Access }) {
  const { t } = useTranslation();
  const start = draftOf(access, p.id && `agents:${p.id}`);
  const { d, set, text, error, changed, window } = useDraft({ ...p, onSaved: (id) => { reload('agents', 'access'); p.onSaved?.(id); } },
    { ...Object.fromEntries(FIELDS.map((k) => [k, from[k] ?? ''])) as unknown as Pick<Agent, (typeof FIELDS)[number]>, model: from.model || 'inherit', access: start }, {
      title: p.id ?? t('kind.agent.new'), savedId: (x) => x.name.trim(),
      check: (x) => ({ name: /^[a-z0-9][a-z0-9-]*$/.test(x.name.trim()) ? '' : 'slug', description: x.description.trim() ? '' : 'description', prompt: x.prompt.trim() ? '' : 'prompt' }),
      save: async ({ access: tools, ...x }, { access: other, ...own }) => {
        const name = x.name.trim(), change = changesOf(tools, start);
        if (!p.id || Object.keys(own).length) await api(p.id ? `agents/${at(p.id)}/save` : 'agents/create', { ...x, name, description: x.description.trim(), model: x.model === 'inherit' ? '' : x.model.trim(), tools: x.tools.trim(), disallowedTools: x.disallowedTools.trim() });
        if (other && Object.keys(change).length) await saveAccess([[`agents:${name}`, change]]);
      },
    });
  const tab = (id: string, label: string, keys: (keyof typeof d)[], body: React.ReactNode) => ({ id, label, body, changed: keys.some((k) => k in changed), wrong: keys.some((k) => !!error(k)) });
  return (
    <EditorWindow {...window} mayRepeat={!p.id && !!from.name}>
      <FormTabs first={p.id ? 'prompt' : 'general'} tabs={[
        tab('general', t('editor.general'), ['name', 'description', 'model'], (
          <Stack gap="sm">
            {!p.id && <TextInput label={t('f.name')} required data-autofocus placeholder={'sql-reviewer'} {...text('name')} />}
            <Textarea {...info('agentDescription', t('f.description'))} required autosize minRows={2} {...text('description')} />
            <Option id="agent-model"><PickLink kind="alias" free {...info('agentModel', t('f.model'))} value={d.model} onChange={(v) => set({ model: v ?? '' })} description={all.models.find((m) => m.name === d.model)?.routes_to ?? t('agent.pattern')}
              options={all.models.map((m) => ({ value: m.name, label: m.name, fixed: m.name === 'inherit' }))} /></Option>
          </Stack>
        )),
        tab('prompt', t('f.prompt'), ['prompt'], <CodeArea label={t('f.prompt')} required minRows={14} maxRows={30} {...text('prompt')} />),
        tab('access', t('f.access'), ['access', 'tools', 'disallowedTools'], (
          <Stack gap="sm">
            <AccessFields d={access} value={d.access} onChange={(x) => set({ access: x })} />
            <Alert color="blue" variant="light">{t('agent.toolsHint')}</Alert>
            <SimpleGrid cols={{ base: 1, sm: 2 }}>
              <TextInput label={t('f.onlyTools')} description={t('agent.onlyHint')} {...text('tools')} />
              <TextInput label={t('f.neverTools')} placeholder={'Edit, Write, WebSearch'} {...text('disallowedTools')} />
            </SimpleGrid>
          </Stack>
        )),
      ]} />
    </EditorWindow>
  );
}
function Load({ copy, ...p }: EditorProps & { copy?: boolean }) {
  const { t } = useTranslation();
  const q = useAgents(), access = useAccess(), from = p.id ? q.data?.agents.find((a) => a.name === p.id) : BLANK;
  if (!q.data || !access.data || !from) return <WaitWindow title={p.id ?? t('kind.agent.new')} error={q.error ?? access.error} gone={!!q.data && !from && !q.isFetching} />;
  return <AgentForm {...p} {...(copy ? { id: null, from: { ...from, name: `${from.name}-copy` } } : { from })} all={q.data} access={access.data} />;
}
registerEditor('agent', Load);
registerWindow('agent-copy', (p) => <Load {...p} copy />);
