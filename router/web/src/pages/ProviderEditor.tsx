import { Alert, Button, Fieldset, NumberInput, Select, SimpleGrid, Stack, Switch, Text, TextInput } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { reload, startJob } from '../app/api';
import { useApi, useRouting } from '../app/data';
import type { Routing } from '../app/types';
import { info } from '../help/help';
import { EditorWindow, registerEditor, useEditor, type EditorProps } from '../kit/EditorStack';
import { Option } from '../kit/Option';
import { useDraft } from '../kit/useDraft';
import { WaitWindow } from '../kit/Wait';

interface TypeDef { type: string; label: string; auth: 'oauth' | 'api_key' | 'cookie'; plans: string[]; default_plan: string; default_tier: number; needs_base_url: boolean; privacy_ok: boolean }
/** What aliases, sub-agents and the lists show follows the providers. */
const withReload = (p: EditorProps): EditorProps => ({ ...p, onSaved: (id) => { reload('hub', 'routing', 'agents', 'limits'); p.onSaved?.(id); } });

export function useTiers() {
  const { t } = useTranslation();
  return [{ value: '1', label: t('provider.tier1') }, { value: '2', label: t('provider.tier2') }, { value: '3', label: t('provider.tier3') }];
}

function NewProvider({ types, ...p }: EditorProps & { types: TypeDef[] }) {
  const { t } = useTranslation();
  const tiers = useTiers();
  const from = (x: TypeDef) => ({ type: x.type, plan: x.default_plan, tier: x.default_tier, privacy_ok: x.privacy_ok });
  const { d, set, text, window } = useDraft(withReload(p), { ...from(types[0]), name: '', base_url: '' }, {
    title: t('kind.provider.new'), savedId: (x) => x.name.trim() || x.type,
    check: (x) => ({ name: x.name && !/^[a-z0-9][a-z0-9-]*$/.test(x.name.trim()) ? 'slug' : '', base_url: types.find((y) => y.type === x.type)!.needs_base_url && !/^https?:\/\/./.test(x.base_url.trim()) ? 'url' : '' }),
    save: (x) => startJob({ action: 'add', ...x, name: x.name.trim() || x.type, base_url: types.find((y) => y.type === x.type)!.needs_base_url ? x.base_url.trim() : undefined }),
  });
  const type = types.find((x) => x.type === d.type)!;
  return (
    <EditorWindow {...window} mayRepeat saveLabel={t('provider.start')}>
      <Stack gap="sm">
        <Select label={t('f.type')} searchable allowDeselect={false} data={types.map((x) => ({ value: x.type, label: `${x.type}: ${x.label}` }))} value={d.type} onChange={(v) => v && set(from(types.find((x) => x.type === v)!))} description={t(`provider.auth_${type.auth}`)} />
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <TextInput {...info('providerName', t('f.name'))} placeholder={d.type} {...text('name')} />
          {type.plans.length > 1 && <Select label={t('f.plan')} allowDeselect={false} data={type.plans} value={d.plan} onChange={(v) => v && set({ plan: v })} />}
          <Select {...info('tier', t('f.tier'))} allowDeselect={false} data={tiers} value={String(d.tier)} onChange={(v) => set({ tier: Number(v) })} />
        </SimpleGrid>
        {type.needs_base_url && <TextInput label={t('f.baseUrl')} required placeholder={'https://example.com/v1'} {...text('base_url')} />}
        <Switch {...info('privacy', t('f.privacy'))} checked={d.privacy_ok} onChange={(e) => set({ privacy_ok: e.currentTarget.checked })} />
        <Alert color="blue" variant="light">{t('provider.next')}</Alert>
      </Stack>
    </EditorWindow>
  );
}

function EditProvider({ row, ...p }: EditorProps & { row: Routing['providers'][number] }) {
  const { t } = useTranslation();
  const editor = useEditor(), tiers = useTiers();
  const { d, set, window } = useDraft(withReload(p), { enabled: row.enabled, plan: row.plan ?? '', tier: row.tier, weight: row.weight, privacy_ok: row.privacy_ok, price_in: row.price_in, price_out: row.price_out, prepaid: row.prepaid }, {
    title: row.name,
    // Only what changed: sending the same prepaid balance again would restart its count.
    save: (_, { enabled, ...rest }) => startJob({ action: 'bulk', items: [
      ...(Object.keys(rest).length ? [{ action: 'provider-set', name: row.name, ...rest }] : []),
      ...(enabled === undefined ? [] : [{ action: enabled ? 'enable' : 'disable', name: row.name }]),
    ] }),
  });
  const usd = (key: 'price_in' | 'price_out' | 'prepaid') => ({ min: 0, prefix: '$', value: d[key], onChange: (v: string | number) => set({ [key]: Number(v) || 0 }) });
  return (
    <EditorWindow {...window} footer={<Button variant="light" onClick={() => editor.open('models', row.name)}>{t('provider.models')}</Button>}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">{row.plan ? t('provider.typePlan', { type: row.type, plan: row.plan }) : row.type}</Text>
        <Option id="enabled"><Switch label={t('f.enabled')} checked={d.enabled} onChange={(e) => set({ enabled: e.currentTarget.checked })} /></Option>
        <Option id="privacy"><Switch {...info('privacy', t('f.privacy'))} checked={d.privacy_ok} onChange={(e) => set({ privacy_ok: e.currentTarget.checked })} /></Option>
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          {row.plans.length > 1 && <Select label={t('f.plan')} allowDeselect={false} data={row.plans} value={d.plan} onChange={(v) => v && set({ plan: v })} />}
          <Option id="tier"><Select {...info('tier', t('f.tier'))} allowDeselect={false} data={tiers} value={String(d.tier)} onChange={(v) => set({ tier: Number(v) })} /></Option>
          <Option id="weight"><NumberInput {...info('weight', t('f.weight'))} value={d.weight} onChange={(v) => set({ weight: Number(v) || 0 })} /></Option>
        </SimpleGrid>
        <Option id="prices"><Fieldset legend={t('f.prices')}>
          <Text size="xs" c="dimmed" mb="xs">{t('provider.pricesHint')}</Text>
          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <NumberInput label={t('f.priceIn')} {...usd('price_in')} />
            <NumberInput label={t('f.priceOut')} {...usd('price_out')} />
            <NumberInput {...info('prepaid', t('f.prepaid'))} {...usd('prepaid')} />
          </SimpleGrid>
        </Fieldset></Option>
      </Stack>
    </EditorWindow>
  );
}

function ProviderEditor(p: EditorProps) {
  const { t } = useTranslation();
  const catalog = useApi<{ types: TypeDef[] }>('catalog', 'catalog', { enabled: !p.id }), routing = useRouting();
  if (!p.id) return catalog.data ? <NewProvider {...p} types={catalog.data.types} /> : <WaitWindow title={t('kind.provider.new')} error={catalog.error} />;
  const row = routing.data?.providers.find((x) => x.name === p.id);
  return row ? <EditProvider {...p} row={row} /> : <WaitWindow title={p.id} error={routing.error} gone={!!routing.data && !routing.isFetching} />;
}
registerEditor('provider', ProviderEditor);
