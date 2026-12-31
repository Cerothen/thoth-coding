import { NumberInput, Select, SimpleGrid, Stack, Text } from '@mantine/core';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { api, at, reload, startJob } from '../app/api';
import { splitAccess, useAccess, useAgents, useRouting, useThothMcp } from '../app/data';
import { EditorWindow, registerWindow, type EditorProps } from '../kit/EditorStack';
import { eachOf, nameList } from '../kit/notify';
import { useDraft } from '../kit/useDraft';
import { WaitWindow } from '../kit/Wait';
import { changesOf, KEEP, saveAccess, type AccessDraft } from './access';
import { AccessFields } from './AccessFields';
import { useTiers } from './ProviderEditor';
import { AreaFields, saveAreas } from './ThothMcp';

/** Windows that change several items at once. Every field starts as "Leave as it is"; their id holds the names, one a line. */
const names = (p: EditorProps) => p.id!.split('\n');
const NO_ACCESS: AccessDraft = { areas: {}, rules: { deny: '', ask: '', allow: '' } };
interface Choice { value: string; label: string }

function Keep({ label, data, value, onChange, description }: { label: string; description?: string; data: Choice[]; value: string; onChange: (v: string) => void }) {
  const { t } = useTranslation();
  return <Select label={label} description={description} allowDeselect={false} searchable data={[{ value: KEEP, label: t('bulk.keep') }, ...data]} value={value} onChange={(v) => onChange(v ?? KEEP)} />;
}
const Fields = ({ of, children }: { of: string[]; children: ReactNode }) => <Stack gap="sm"><Text size="sm" c="dimmed">{nameList(of)}</Text>{children}</Stack>;

function Providers(p: EditorProps) {
  const { t } = useTranslation();
  const tiers = useTiers(), all = names(p), yesNo = [{ value: 'yes', label: t('common.yes') }, { value: 'no', label: t('common.no') }];
  const { d, set, window } = useDraft({ ...p, onSaved: () => reload('hub', 'routing', 'agents') }, { state: KEEP, tier: KEEP, weight: '' as string | number, privacy: KEEP }, {
    title: t('bulk.providers', { count: all.length }),
    save: (x) => {
      const change = { ...(x.tier && { tier: Number(x.tier) }), ...(x.weight !== '' && { weight: Number(x.weight) }), ...(x.privacy && { privacy_ok: x.privacy === 'yes' }) };
      return startJob({ action: 'bulk', items: all.flatMap((name) => [...(Object.keys(change).length ? [{ action: 'provider-set', name, ...change }] : []), ...(x.state ? [{ action: x.state, name }] : [])]) });
    },
  });
  return (
    <EditorWindow {...window}><Fields of={all}><SimpleGrid cols={{ base: 1, sm: 2 }}>
      <Keep label={t('f.status')} data={[{ value: 'enable', label: t('f.enabled') }, { value: 'disable', label: t('state.disabled') }]} value={d.state} onChange={(state) => set({ state })} />
      <Keep label={t('f.privacy')} data={yesNo} value={d.privacy} onChange={(privacy) => set({ privacy })} />
      <Keep label={t('f.tier')} data={tiers} value={d.tier} onChange={(tier) => set({ tier })} />
      <NumberInput label={t('f.weight')} placeholder={t('bulk.keep')} value={d.weight} onChange={(weight) => set({ weight })} />
    </SimpleGrid></Fields></EditorWindow>
  );
}

function Aliases(p: EditorProps) {
  const { t } = useTranslation();
  const all = names(p), q = useRouting(), ed = q.data?.editor;
  const { d, set, window } = useDraft({ ...p, onSaved: () => reload('hub', 'routing', 'agents') }, { first: KEEP, local: KEEP, escalate: KEEP }, {
    title: t('bulk.aliases', { count: all.length }),
    save: async (x) => {
      const items = all.flatMap((name) => {
        const a = ed!.aliases.find((y) => y.name === name)!, order = a.targets.map((y) => y.provider);
        const change = { ...(x.local && !a.local && { local_fallback: x.local === 'yes' }), ...(x.escalate && x.escalate !== name && { escalate_to: x.escalate === STAY ? '' : x.escalate }) };
        return [...(Object.keys(change).length ? [{ action: 'alias-set', alias: name, ...change }] : []),
          ...(x.first && order.includes(x.first) && order[0] !== x.first ? [{ action: 'routing-order', alias: name, providers: [x.first, ...order.filter((o) => o !== x.first)] }] : [])];
      });
      if (!items.length) throw new Error(t('bulk.nothing'));
      return startJob({ action: 'bulk', items });
    },
  });
  if (!ed) return <WaitWindow title={t('bulk.aliases', { count: all.length })} error={q.error} />;
  return (
    <EditorWindow {...window}><Fields of={all}>
      <Keep label={t('bulk.first')} description={t('bulk.firstHint')} data={ed.providers.map((x) => ({ value: x.name, label: x.name }))} value={d.first} onChange={(first) => set({ first })} />
      <Keep label={t('bulk.local')} data={[{ value: 'yes', label: t('bulk.localYes') }, { value: 'no', label: t('bulk.localNo') }]} value={d.local} onChange={(local) => set({ local })} />
      <Keep label={t('f.escalate')} data={[{ value: STAY, label: t('alias.stay') }, ...ed.aliases.map((a) => ({ value: a.name, label: a.name }))]} value={d.escalate} onChange={(escalate) => set({ escalate })} />
    </Fields></EditorWindow>
  );
}
const STAY = '(stay)';

function AgentsBulk(p: EditorProps) {
  const { t } = useTranslation();
  const all = names(p), q = useAgents(), access = useAccess().data;
  const { d, set, window } = useDraft({ ...p, onSaved: () => reload('agents', 'access') }, { model: KEEP, access: NO_ACCESS }, {
    title: t('bulk.agents', { count: all.length }),
    save: async (x) => {
      const change = changesOf(x.access, NO_ACCESS);
      if (Object.keys(change).length) await saveAccess(all.map((n) => [`agents:${n}`, change]));
      if (x.model) await eachOf(all, (n) => api(`agents/${at(n)}/save`, { ...q.data!.agents.find((a) => a.name === n), model: x.model === 'inherit' ? '' : x.model }));
    },
  });
  if (!q.data || !access) return <WaitWindow title={t('bulk.agents', { count: all.length })} error={q.error} />;
  return (
    <EditorWindow {...window}><Fields of={all}>
      <Keep label={t('f.model')} data={q.data.models.map((m) => ({ value: m.name, label: `${m.name}: ${m.routes_to}` }))} value={d.model} onChange={(model) => set({ model })} />
      <AccessFields several d={access} value={d.access} onChange={(x) => set({ access: x })} />
    </Fields></EditorWindow>
  );
}

function AccessBulk(p: EditorProps) {
  const { t } = useTranslation();
  const all = names(p), q = useAccess();
  const { d, set, window } = useDraft(p, { access: NO_ACCESS }, { title: t('bulk.access', { count: all.length }), save: (x) => saveAccess(all.map((id) => [id, changesOf(x.access, NO_ACCESS)])) });
  if (!q.data) return <WaitWindow title={t('f.access')} error={q.error} />;
  return <EditorWindow {...window}><Fields of={all.map((id) => splitAccess(id)[1] || t('access.everyone'))}><AccessFields several inherits={!all.includes('default:')} d={q.data} value={d.access} onChange={(access) => set({ access })} /></Fields></EditorWindow>;
}

function ClientsBulk(p: EditorProps) {
  const { t } = useTranslation();
  const all = names(p), q = useThothMcp();
  const { d, set, window } = useDraft<{ areas: Record<string, string> }>(p, { areas: {} }, { title: t('bulk.clients', { count: all.length }), save: (x) => saveAreas(q.data!, all, x.areas) });
  return q.data ? <EditorWindow {...window}><Fields of={all}><AreaFields several clients={all} d={q.data} value={d.areas} onChange={(areas) => set({ areas })} /></Fields></EditorWindow> : <WaitWindow title={t('tabs.thothMcp')} error={q.error} />;
}

registerWindow('providers', Providers);
registerWindow('aliases', Aliases);
registerWindow('agents', AgentsBulk);
registerWindow('accesses', AccessBulk);
registerWindow('thothmcps', ClientsBulk);
