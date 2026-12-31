import { Alert, Anchor, Badge, Button, Card, Checkbox, Group, PasswordInput, Select, SimpleGrid, Stack, Text, TextInput, Title, UnstyledButton } from '@mantine/core';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { reload, startJob } from '../app/api';
import { useApi } from '../app/data';
import { EditorWindow, type EditorProps } from '../kit/EditorStack';
import { CodeArea, Pre } from '../kit/parts';
import { useDraft } from '../kit/useDraft';
import { WaitWindow } from '../kit/Wait';

interface Field { key: string; label: string; type?: 'text' | 'secret' | 'bool' | 'choice'; secret?: boolean; required?: boolean; default?: string | boolean | number; placeholder?: string; help?: string; options?: { value: string; label: string }[] }
interface Preset { preset: string; label: string; category?: string; vendor?: string; description?: string; docs?: string; risk_level?: string; auth?: string; setup?: string; confirm?: string; fields?: Field[]; [fact: string]: unknown }
const RISK: Record<string, string> = { low: 'green', moderate: 'blue', high: 'orange', critical: 'red' };
const FACTS = ['purpose', 'risks', 'access', 'safe_defaults', 'requires', 'install', 'popularity'] as const;

function Risk({ level = 'moderate' }: { level?: string }) {
  const { t } = useTranslation();
  return <Badge size="sm" variant="light" color={RISK[level] ?? 'gray'} tt="none">{t('mcp.risk', { level })}</Badge>;
}

/** A new MCP server: first choose an integration, then fill in its form. */
export function NewMcp(p: EditorProps) {
  const { t } = useTranslation();
  const q = useApi<{ presets: Preset[] }>('mcpcatalog', 'mcp/catalog'), [chosen, setChosen] = useState<Preset | 'custom'>(), [find, setFind] = useState('');
  const props = { ...p, onSaved: (id: string) => { reload('mcp'); p.onSaved?.(id); } }, back = () => setChosen(undefined);
  if (chosen === 'custom') return <Custom {...props} back={back} />;
  if (chosen) return <FromPreset {...props} x={chosen} back={back} />;
  if (!q.data) return <WaitWindow title={t('kind.mcp.new')} error={q.error} />;
  const words = find.trim().toLowerCase(), group = (x: Preset) => x.category ?? t('mcp.otherCategory');
  const hits = q.data.presets.filter((x) => [x.label, x.preset, x.description, x.category, x.vendor].join(' ').toLowerCase().includes(words));
  return (
    <EditorWindow title={t('kind.mcp.new')} footer={<Button variant="light" onClick={() => setChosen('custom')}>{t('mcp.custom')}</Button>}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">{t('mcp.pick')}</Text>
        <TextInput type="search" data-autofocus aria-label={t('mcp.find')} placeholder={t('mcp.find')} value={find} onChange={(e) => setFind(e.currentTarget.value)} />
        {hits.length === 0 && <Text size="sm" c="dimmed">{t('search.none')}</Text>}
        {[...new Set(hits.map(group))].sort().map((g) => (
          <div key={g}>
            <Title order={5} mb="xs">{g}</Title>
            <SimpleGrid cols={{ base: 1, sm: 2 }}>{hits.filter((x) => group(x) === g).map((x) => (
              <UnstyledButton key={x.preset} onClick={() => setChosen(x)}><Card withBorder padding="sm" h="100%">
                <Group justify="space-between" wrap="nowrap" align="flex-start"><Text fw={600} size="sm">{x.label}</Text><Risk level={x.risk_level} /></Group>
                <Text size="xs" c="dimmed">{[x.vendor, x.auth === 'oauth' && t('mcp.oauth')].filter(Boolean).join(' · ')}</Text>
                <Text size="sm" mt={4}>{x.description}</Text>
              </Card></UnstyledButton>
            ))}</SimpleGrid>
          </div>
        ))}
      </Stack>
    </EditorWindow>
  );
}

function FromPreset({ x, back, ...p }: EditorProps & { x: Preset; back: () => void }) {
  const { t } = useTranslation();
  const fields = x.fields ?? [], kind = (f: Field) => f.type ?? (f.secret ? 'secret' : 'text');
  const { d, set, text, error, window } = useDraft(p, { name: x.preset, agreed: false, values: Object.fromEntries(fields.map((f) => [f.key, kind(f) === 'secret' ? '' : String(f.default ?? (kind(f) === 'bool' ? false : ''))])) as Record<string, string> }, {
    title: x.label, savedId: (y) => y.name.trim(),
    check: (y) => ({ name: y.name.trim() ? '' : 'name', values: fields.some((f) => f.required && !y.values[f.key]) ? 'required' : '', agreed: x.confirm && !y.agreed ? 'agree' : '' }),
    save: (y) => startJob({ action: 'mcp-preset', preset: x.preset, name: y.name.trim(), values: { ...y.values, ...(x.confirm && { confirm_risk: 'yes' }) } }),
  });
  const value = (f: Field) => ({ label: f.label, description: f.help, required: f.required, error: f.required && !d.values[f.key] ? error('values') : undefined });
  const put = (f: Field, v: string) => set({ values: { ...d.values, [f.key]: v } });
  return (
    <EditorWindow {...window} mayRepeat saveLabel={t('common.add')} footer={<Button variant="subtle" onClick={back}>{t('common.back')}</Button>}>
      <Stack gap="sm">
        <Group gap="xs"><Text size="sm">{x.description}</Text><Risk level={x.risk_level} />{x.docs && <Anchor size="sm" href={x.docs} target="_blank" rel="noopener">{t('mcp.docs')}</Anchor>}</Group>
        {FACTS.filter((k) => x[k]).map((k) => <div key={k}><Text size="xs" c="dimmed">{t(`mcp.fact_${k}`)}</Text><Text size="sm">{String(x[k])}</Text></div>)}
        {x.setup && <div><Text size="xs" c="dimmed" mb={4}>{t('mcp.setup')}</Text><Pre text={x.setup} max={400} /></div>}
        <TextInput label={t('f.name')} required description={t('mcp.nameHint', { example: `${x.preset}-work` })} {...text('name')} />
        {fields.map((f) => (kind(f) === 'bool' ? <Checkbox key={f.key} label={f.label} description={f.help} checked={d.values[f.key].toLowerCase() === 'true'} onChange={(e) => put(f, String(e.currentTarget.checked))} />
          : kind(f) === 'choice' ? <Select key={f.key} {...value(f)} allowDeselect={false} data={f.options?.map((o) => ({ value: String(o.value), label: o.label }))} value={d.values[f.key]} onChange={(v) => put(f, v ?? '')} />
            : kind(f) === 'secret' ? <PasswordInput key={f.key} {...value(f)} autoComplete="off" placeholder={f.placeholder} value={d.values[f.key]} onChange={(e) => put(f, e.currentTarget.value)} />
              : <TextInput key={f.key} {...value(f)} placeholder={f.placeholder} value={d.values[f.key]} onChange={(e) => put(f, e.currentTarget.value)} />))}
        {x.confirm && <Alert color="orange" variant="light"><Checkbox label={t('mcp.agree', { what: x.confirm })} checked={d.agreed} error={error('agreed')} onChange={(e) => set({ agreed: e.currentTarget.checked })} /></Alert>}
        {x.auth === 'oauth' && <Text size="xs" c="dimmed">{t('mcp.oauthNext')}</Text>}
      </Stack>
    </EditorWindow>
  );
}

const KINDS = ['npx', 'uvx', 'stdio', 'http', 'sse'] as const;
function Custom({ back, ...p }: EditorProps & { back: () => void }) {
  const { t } = useTranslation();
  const pack = (k: string) => k === 'npx' || k === 'uvx', remote = (k: string) => k === 'http' || k === 'sse';
  const { d, set, text, window } = useDraft(p, { name: '', kind: 'npx', package: '', command: '', args: '', env: '', url: '', headers: '', client_id: '', client_secret: '', callback_port: '' }, {
    title: t('mcp.custom'), savedId: (x) => x.name.trim(),
    check: (x) => ({ name: x.name.trim() ? '' : 'name', package: pack(x.kind) && !x.package.trim() ? 'package' : '', command: x.kind === 'stdio' && !x.command.trim() ? 'command' : '', url: remote(x.kind) && !/^https?:\/\/./.test(x.url.trim()) ? 'url' : '' }),
    save: (x) => startJob({ action: 'mcp-add', name: x.name.trim(), kind: x.kind, ...(remote(x.kind)
      ? { url: x.url.trim(), headers: x.headers, client_id: x.client_id.trim(), client_secret: x.client_secret, callback_port: x.callback_port.trim() }
      : { ...(pack(x.kind) ? { package: x.package.trim() } : { command: x.command }), args: x.args, env: x.env }) }),
  });
  return (
    <EditorWindow {...window} saveLabel={t('common.add')} footer={<Button variant="subtle" onClick={back}>{t('common.back')}</Button>}>
      <Stack gap="sm">
        <Alert color="orange" variant="light">{t('mcp.trust')}</Alert>
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <TextInput label={t('f.name')} required data-autofocus placeholder={'my-server'} {...text('name')} />
          <Select label={t('f.type')} allowDeselect={false} data={KINDS.map((k) => ({ value: k, label: t(`mcp.kind_${k}`) }))} value={d.kind} onChange={(v) => v && set({ kind: v })} />
        </SimpleGrid>
        {pack(d.kind) && <TextInput label={t('f.package')} required placeholder={'@scope/some-mcp-server'} {...text('package')} />}
        {d.kind === 'stdio' && <TextInput label={t('f.command')} required placeholder={'/usr/local/bin/my-mcp --stdio'} {...text('command')} />}
        {!remote(d.kind) ? <>
          <TextInput label={t('mcp.moreArgs')} placeholder={'--read-only --port 0'} {...text('args')} />
          <CodeArea label={t('f.env')} description={t('mcp.envHint')} {...text('env')} />
        </> : <>
          <TextInput label={t('f.url')} required placeholder={'https://example.com/mcp'} {...text('url')} />
          <CodeArea label={t('f.headers')} description={t('mcp.headersHint')} placeholder={'Authorization: Bearer ...'} {...text('headers')} />
          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <TextInput label={t('mcp.clientId')} {...text('client_id')} />
            <PasswordInput label={t('mcp.clientSecret')} autoComplete="off" {...text('client_secret')} />
            <TextInput label={t('mcp.callback')} description={t('mcp.callbackHint')} placeholder={'8765'} {...text('callback_port')} />
          </SimpleGrid>
        </>}
      </Stack>
    </EditorWindow>
  );
}
