import { Fieldset, Group, Select, SimpleGrid, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { useAccess } from '../app/data';
import type { Access } from '../app/types';
import { CodeArea, Rich } from '../kit/parts';
import { INHERIT, KEEP, RULE_KINDS, summary, type AccessDraft } from './access';

/** Which tools an entry may use. `several`: for more than one entry, where a field can stay as it is. */
export function AccessFields({ d, value, onChange, inherits = true, several }: { d: Access; value: AccessDraft; onChange: (v: AccessDraft) => void; inherits?: boolean; several?: boolean }) {
  const { t } = useTranslation();
  const choices = [...(several ? [{ value: KEEP, label: t('bulk.keep') }] : []), ...(inherits ? [{ value: INHERIT, label: t('access.inherit') }] : []), ...d.modes.map((m) => ({ value: m.mode, label: `${m.mode}: ${m.description}` }))];
  return (
    <Stack gap="sm">
      <SimpleGrid cols={{ base: 1, sm: 2 }}>
        {d.areas.map((a) => <Select key={a.area} label={a.area} description={a.description} allowDeselect={false} data={choices} value={value.areas[a.area] ?? KEEP} onChange={(v) => onChange({ ...value, areas: { ...value.areas, [a.area]: v ?? KEEP } })} />)}
      </SimpleGrid>
      {!several && (
        <Fieldset legend={t('access.rules')}>
          <Text size="xs" c="dimmed" mb="xs" component="p" mt={0}><Rich text={t('access.rulesHint')} /></Text>
          <Stack gap="sm">{RULE_KINDS.map((k) => <CodeArea key={k} label={t(`access.rule_${k}`)} value={value.rules[k]} onChange={(e) => onChange({ ...value, rules: { ...value.rules, [k]: e.currentTarget.value } })} />)}</Stack>
        </Fieldset>
      )}
    </Stack>
  );
}

/** "deny: web, shell · 2 rules", or that everything is inherited. */
export function AccessSummary({ id }: { id: string }) {
  const { t } = useTranslation();
  const d = useAccess().data;
  if (!d) return null;
  const { modes, rules } = summary(d, id);
  if (!modes.length && !rules) return <Text size="sm" c="dimmed" span>{t('access.inherits')}</Text>;
  return <Group gap="xs">{modes.map((m) => <Text key={m.mode} size="sm" span><Text span inherit fw={600} c={m.mode === 'deny' ? 'red' : undefined}>{m.mode}</Text> {m.areas.join(', ')}</Text>)}{rules > 0 && <Text size="sm" span>{t('access.ruleCount', { count: rules })}</Text>}</Group>;
}
/** The same as one text, for sorting, filters and cards. */
export function useAccessText() {
  const d = useAccess().data;
  return (id: string) => (d ? summary(d, id).modes.map((m) => `${m.mode} ${m.areas.join(' ')}`).join(' ') : '');
}
