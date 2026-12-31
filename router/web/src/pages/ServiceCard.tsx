import { Badge, Button, Card, Group, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { controllable, openUrl } from '../app/links';
import type { Service } from '../app/types';
import { useEditor } from '../kit/EditorStack';
import { Line, OutLink } from '../kit/parts';
import { useServiceActions } from './serviceActions';

export function ServiceState({ s }: { s: Service }) {
  const { t } = useTranslation();
  const [color, text] = !s.probe ? ['gray', t('service.unwatched')] : s.health?.ok ? ['green', t('service.running')] : ['red', t('service.silent')];
  return <Badge variant="light" color={color} title={s.probe ? undefined : t('service.unwatchedHint')}>{text}</Badge>;
}

/** One service on the overview: is it up, open it, look into it. */
export function ServiceCard({ s, version }: { s: Service; version?: string }) {
  const { t } = useTranslation();
  const editor = useEditor(), act = useServiceActions(), url = openUrl(s);
  return (
    <Card withBorder>
      <Stack gap={6} h="100%">
        <Group justify="space-between" wrap="nowrap" align="flex-start"><Text fw={600}>{s.title}</Text>{url && <OutLink href={url}>{t('common.open')}</OutLink>}</Group>
        <Text size="xs" c="dimmed" style={{ flex: 1 }}>{s.purpose}</Text>
        <Line label={t('f.status')}><ServiceState s={s} /></Line>
        <Line label={t('f.version')}>{version ?? '–'}</Line>
        <Group gap={4}>
          <Button size="compact-xs" variant="subtle" onClick={() => editor.open('service', s.name)}>{t('service.details')}</Button>
          {controllable(s) && <Button size="compact-xs" variant="subtle" onClick={() => void act('restart', [s.name])}>{t('service.restart')}</Button>}
        </Group>
      </Stack>
    </Card>
  );
}
