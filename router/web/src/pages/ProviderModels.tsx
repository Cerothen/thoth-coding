import { Alert, Badge, Button, Checkbox, Group, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { at, reload, startJob } from '../app/api';
import { useApi } from '../app/data';
import { EditorWindow, registerWindow, type EditorProps } from '../kit/EditorStack';
import { useDraft } from '../kit/useDraft';
import { WaitWindow } from '../kit/Wait';

interface Models { available: string[]; current: string[]; suggested: string[]; blocked?: Record<string, string>; extra?: Record<string, string>; plan?: string; plan_detected?: boolean }

function Choice({ data, ...p }: EditorProps & { data: Models }) {
  const { t } = useTranslation();
  const blocked = data.blocked ?? {}, known = data.current.filter((m) => data.available.includes(m));
  const usable = data.available.filter((m) => !(m in blocked)), start = known.length ? known : data.suggested;
  const { d, set, error, window } = useDraft({ ...p, onSaved: () => reload('hub', 'routing', 'agents') }, { models: usable.filter((m) => start.includes(m)) }, {
    title: t('provider.modelsOf', { name: p.id }), check: (x) => ({ models: x.models.length ? '' : 'oneModel' }),
    save: (x) => startJob({ action: 'models', name: p.id, models: x.models }),
  });
  // The suggestion itself is worth saving when nothing was chosen before.
  return (
    <EditorWindow {...window} mayRepeat={!known.length} footer={<Group gap="xs">
      <Button variant="light" onClick={() => set({ models: usable.filter((m) => data.suggested.includes(m)) })}>{t('provider.suggested')}</Button>
      <Button variant="subtle" onClick={() => set({ models: [] })}>{t('provider.none')}</Button>
    </Group>}>
      <Stack gap="xs">
        <Text size="sm" c="dimmed">{t('provider.modelsHint', { all: data.available.length, usable: usable.length })}{data.plan_detected && ` ${t('provider.planRead', { plan: data.plan })}`}</Text>
        {error('models') && <Alert color="red">{error('models')}</Alert>}
        {data.available.map((m) => (
          <Checkbox key={m} disabled={m in blocked} checked={d.models.includes(m)} description={blocked[m]}
            onChange={(e) => set({ models: usable.filter((x) => (x === m ? e.currentTarget.checked : d.models.includes(x))) })}
            label={<Group gap="xs"><span>{m}</span>{data.extra?.[m] && <Badge size="sm" variant="light" color="orange" tt="none">{data.extra[m]}</Badge>}{data.suggested.includes(m) && <Badge size="sm" variant="light" color="gray" tt="none">{t('provider.suggested')}</Badge>}</Group>} />
        ))}
      </Stack>
    </EditorWindow>
  );
}
function ProviderModels(p: EditorProps) {
  const { t } = useTranslation();
  const q = useApi<Models>('models', `providers/${at(p.id!)}/models`);
  return q.data ? <Choice {...p} data={q.data} /> : <WaitWindow title={t('provider.modelsOf', { name: p.id })} error={q.error} />;
}
registerWindow('models', ProviderModels);
