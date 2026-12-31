import { Alert, Fieldset, Select, SimpleGrid, Stack, Text, TextInput } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { reload, startJob } from '../app/api';
import { useRouting } from '../app/data';
import type { AliasSettings, Routing } from '../app/types';
import { info } from '../help/help';
import { EditorWindow, registerEditor, registerWindow, type EditorProps } from '../kit/EditorStack';
import { LinkList, PickLink } from '../kit/Links';
import { Option } from '../kit/Option';
import { useDraft } from '../kit/useDraft';
import { WaitWindow } from '../kit/Wait';

const BLANK: AliasSettings = { name: '', description: '', local: false, local_fallback: true, escalate_to: '', shipped: false, default: false, targets: [] };

function AliasForm({ from, ed, ...p }: EditorProps & { from: AliasSettings; ed: Routing['editor'] }) {
  const { t } = useTranslation();
  const providers = ed.providers.filter((x) => x.models.length), models = (name: string) => ed.providers.find((x) => x.name === name)?.models ?? [];
  const { d, set, text, window } = useDraft({ ...p, onSaved: (id) => { reload('hub', 'routing', 'agents'); p.onSaved?.(id); } }, {
    name: from.name, description: from.description, served: from.local ? 'local' : from.local_fallback ? 'fallback' : 'cloud', escalate_to: from.escalate_to, targets: from.targets,
  }, {
    title: p.id ?? t('kind.alias.new'), savedId: (x) => x.name.trim(),
    check: (x) => ({ name: /^[a-z0-9][a-z0-9.-]*$/.test(x.name.trim()) ? '' : 'aliasName' }),
    save: (x) => startJob({
      action: 'alias-set', alias: x.name.trim(), description: x.description.trim() || x.name.trim(), local: x.served === 'local', local_fallback: x.served === 'fallback',
      escalate_to: x.escalate_to, targets: x.served === 'local' ? [] : x.targets.map((y) => ({ provider: y.provider, model: y.model || models(y.provider)[0] })),
    }),
  });
  // A provider that was made just now gets its first model once the Hub knows its models.
  const modelOf = (name: string) => d.targets.find((x) => x.provider === name)?.model || models(name)[0] || '';
  return (
    <EditorWindow {...window} mayRepeat={!p.id && !!from.name}>
      <Stack gap="sm">
        {from.default && <Alert color="blue" variant="light">{t('alias.defaultHint')}</Alert>}
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          {!p.id && <TextInput {...info('aliasName', t('f.name'))} required data-autofocus placeholder={'thoth-docs'} {...text('name')} />}
          <TextInput label={t('f.purpose')} {...text('description')} />
          <Option id="served"><Select label={t('f.servedBy')} allowDeselect={false} value={d.served} onChange={(v) => v && set({ served: v })} data={[{ value: 'fallback', label: t('alias.fallback') }, { value: 'cloud', label: t('alias.cloud') }, { value: 'local', label: t('alias.local') }]} /></Option>
        </SimpleGrid>
        {d.served !== 'local' && (
          <Option id="targets"><Fieldset legend={t('f.targets')}>
            <Text size="xs" c="dimmed" mb="xs">{t('alias.targetsHint')}</Text>
            <LinkList kind="provider" ordered value={d.targets.map((x) => x.provider)} onChange={(names) => set({ targets: names.map((n) => d.targets.find((x) => x.provider === n) ?? { provider: n, model: '' }) })}
              options={[...providers, ...ed.providers.filter((x) => !x.models.length && d.targets.some((y) => y.provider === x.name))].map((x) => ({ value: x.name, label: x.name, hint: x.enabled ? x.type : t('state.disabled') }))}
              extra={(name) => <Select size="xs" style={{ flex: '2 1 200px' }} searchable allowDeselect={false} aria-label={t('alias.modelOf', { name })} data={[...new Set([modelOf(name), ...models(name)])].filter(Boolean)} value={modelOf(name)} onChange={(v) => v && set({ targets: d.targets.map((x) => (x.provider === name ? { ...x, model: v } : x)) })} />} />
          </Fieldset></Option>
        )}
        <Option id="escalate"><PickLink kind="alias" {...info('escalate', t('f.escalate'))} placeholder={t('alias.stay')} value={d.escalate_to || undefined} onChange={(v) => set({ escalate_to: v ?? '' })} options={ed.aliases.filter((a) => a.name !== p.id).map((a) => ({ value: a.name, label: a.name }))} /></Option>
      </Stack>
    </EditorWindow>
  );
}

function AliasEditor(p: EditorProps) {
  const { t } = useTranslation();
  const q = useRouting(), from = p.id ? q.data?.editor.aliases.find((a) => a.name === p.id) : BLANK;
  return q.data && from ? <AliasForm {...p} from={from} ed={q.data.editor} /> : <WaitWindow title={p.id ?? t('kind.alias.new')} error={q.error} gone={!!q.data && !q.isFetching} />;
}
function AliasCopy(p: EditorProps) {
  const q = useRouting(), from = q.data?.editor.aliases.find((a) => a.name === p.id);
  return q.data && from ? <AliasForm {...p} id={null} from={{ ...from, name: `${from.name}-copy`, default: false }} ed={q.data.editor} /> : <WaitWindow title={p.id!} error={q.error} />;
}
registerEditor('alias', AliasEditor);
registerWindow('alias-copy', AliasCopy);
