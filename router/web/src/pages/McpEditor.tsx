import { Button, Checkbox, Fieldset, Group, Stack, Text, TextInput } from '@mantine/core';
import { IconPlus } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { api, at, reload } from '../app/api';
import { useApi } from '../app/data';
import type { McpConfig } from '../app/types';
import { EditorWindow, registerEditor, type EditorProps } from '../kit/EditorStack';
import { CodeArea } from '../kit/parts';
import { useDraft } from '../kit/useDraft';
import { WaitWindow } from '../kit/Wait';
import { NewMcp } from './McpNew';

interface Value { key: string; value: string; gone?: boolean; fresh?: boolean }

function Config({ c, ...p }: EditorProps & { c: McpConfig }) {
  const { t } = useTranslation();
  const remote = c.url !== undefined, section = remote ? 'headers' : 'env';
  const { d, set, text, error, window } = useDraft({ ...p, onSaved: () => reload('mcp', 'mcpconfig') }, {
    url: c.url ?? '', command: c.command ?? '', args: (c.args ?? []).join('\n'), values: Object.entries(c[section] ?? {}).map(([key, value]): Value => ({ key, value })),
  }, {
    title: p.id!,
    check: (x) => ({ url: remote && !/^https?:\/\/./.test(x.url.trim()) ? 'url' : '', command: !remote && !x.command.trim() ? 'command' : '', values: x.values.some((v) => !v.key.trim() && v.value) ? 'valueName' : '' }),
    save: async (x) => void await api(`mcp/${at(p.id!)}/config`, {
      // null takes a value away. Masked secrets go back as they came, and stay what they are.
      [section]: Object.fromEntries(x.values.filter((v) => v.key.trim()).map((v) => [v.key.trim(), v.gone ? null : v.value])),
      ...(remote ? { url: x.url.trim() } : { command: x.command.trim(), args: x.args.split('\n').map((a) => a.trim()).filter(Boolean) }),
    }),
  });
  const change = (i: number, x: Partial<Value>) => set({ values: d.values.map((v, j) => (j === i ? { ...v, ...x } : v)) });
  return (
    <EditorWindow {...window}>
      <Stack gap="sm">
        {remote ? <TextInput label={t('f.url')} required {...text('url')} /> : <>
          <TextInput label={t('f.command')} required {...text('command')} />
          <CodeArea label={t('f.args')} {...text('args')} />
        </>}
        <Fieldset legend={remote ? t('f.headers') : t('f.env')}>
          <Text size="xs" c="dimmed" mb="xs">{t('mcp.secretHint')}</Text>
          <Stack gap="xs">
            {d.values.map((v, i) => (
              <Group key={i} gap="xs" align="center">
                <TextInput flex="1 1 160px" aria-label={t('f.name')} placeholder={t('f.name')} readOnly={!v.fresh} value={v.key} onChange={(e) => change(i, { key: e.currentTarget.value })} />
                <TextInput flex="2 1 200px" aria-label={t('f.value')} placeholder={t('f.value')} type={v.fresh ? 'password' : 'text'} autoComplete="off" disabled={v.gone} value={v.value} onChange={(e) => change(i, { value: e.currentTarget.value })} />
                <Checkbox label={t('common.delete')} checked={!!v.gone} onChange={(e) => change(i, { gone: e.currentTarget.checked })} />
              </Group>
            ))}
            {error('values') && <Text size="xs" c="red">{error('values')}</Text>}
            <Group><Button size="compact-sm" variant="light" leftSection={<IconPlus size={14} />} onClick={() => set({ values: [...d.values, { key: '', value: '', fresh: true }] })}>{t('mcp.addValue')}</Button></Group>
          </Stack>
        </Fieldset>
        <Text size="xs" c="dimmed">{t('mcp.saveHint')}</Text>
      </Stack>
    </EditorWindow>
  );
}
function McpEditor(p: EditorProps) {
  const q = useApi<{ config: McpConfig }>('mcpconfig', `mcp/${at(p.id ?? '')}/config`, { enabled: !!p.id });
  if (!p.id) return <NewMcp {...p} />;
  return q.data ? <Config {...p} c={q.data.config} /> : <WaitWindow title={p.id} error={q.error} />;
}
registerEditor('mcp', McpEditor);
