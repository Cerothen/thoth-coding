import { Alert, Badge, Button, Card, Group, Select, SimpleGrid, Stack, Text, Title, UnstyledButton } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api, reason } from '../app/api';
import { useAppearance } from '../app/appearance';
import { useHub } from '../app/data';
import { THEMES, themeById } from '../app/themes';
import { LANGUAGES } from '../i18n';
import { useConfirm } from '../kit/Confirm';
import { EditorWindow, registerWindow, useEditor } from '../kit/EditorStack';
import { runJob } from '../kit/jobs';
import { attempt, failed } from '../kit/notify';
import { Option } from '../kit/Option';
import { Details, Lead, Line, LogBox, Rich } from '../kit/parts';
import { Wait } from '../kit/Wait';

/** One theme for everybody. It is worn while it is pointed at and kept with a click. */
export function Personal() {
  const { t } = useTranslation();
  const { now, choose, tryOn } = useAppearance();
  useEffect(() => () => tryOn(null), [tryOn]);
  const pick = (x: { theme?: string; language?: string }) => { tryOn(null); void attempt(() => choose(x), t('common.saved')); };
  const line = '1px solid var(--mantine-color-default-border)';
  return (
    <Stack>
      <Lead text={t('settings.shared')} />
      <Option id="theme">
        <Title order={5} mb="xs">{t('f.theme')}</Title>
        <SimpleGrid cols={{ base: 2, sm: 3, lg: 5 }} onMouseLeave={() => tryOn(null)}>
          {[{ id: '', name: t('settings.likeDevice') }, ...THEMES].map((x) => {
            const look = themeById(x.id, matchMedia('(prefers-color-scheme: dark)').matches), on = now.theme === x.id;
            return (
              <UnstyledButton key={x.id} aria-pressed={on} onMouseEnter={() => tryOn(x.id)} onClick={() => pick({ theme: x.id })} p="xs" style={{ borderRadius: 'var(--mantine-radius-md)', border: line, outline: on ? '2px solid var(--mantine-primary-color-filled)' : undefined }}>
                <div aria-hidden style={{ height: 44, borderRadius: 6, background: look.page, border: line, padding: 6, display: 'flex', gap: 6 }}>
                  <span style={{ flex: 1, borderRadius: 4, background: look.surface }} /><span style={{ width: 26, borderRadius: 4, background: `var(--mantine-color-${look.primary}-6)` }} />
                </div>
                <Text size="sm" mt={6}>{x.name}</Text>
              </UnstyledButton>
            );
          })}
        </SimpleGrid>
      </Option>
      {LANGUAGES.length > 1 && <Select label={t('settings.language')} maw={320} allowDeselect={false} data={LANGUAGES.map((l) => ({ value: l.id, label: l.name }))} value={now.language || LANGUAGES[0].id} onChange={(v) => v && pick({ language: v })} />}
    </Stack>
  );
}

export function Updates() {
  const { t } = useTranslation();
  const editor = useEditor(), confirm = useConfirm(), q = useHub(), u = q.data?.updates;
  if (!u) return <Wait error={q.error} />;
  const run = async () => {
    if (!await confirm({ title: t('update.title'), body: t('update.body'), confirmLabel: t('update.run') })) return;
    // One that runs already is shown too.
    try { await api('update/start', {}); } catch (e) { if (!/already running/.test(reason(e))) { failed(e); return; } }
    editor.open('update', 'thoth');
  };
  return (
    <Stack>
      <Lead text={t('update.lead')} />
      <Option id="update"><Card withBorder maw={716}><Stack gap={6}>
        <Line label={t('update.last')}>{u.last_run ?? t('update.never')}</Line>
        {u.last_outcome && <Line label={t('request.result')}>{u.last_outcome}</Line>}
        <Group mt="xs"><Button onClick={() => void run()}>{t('update.run')}</Button><Button variant="light" onClick={() => void runJob(editor.open, { action: 'update-check' })}>{t('update.check')}</Button></Group>
      </Stack></Card></Option>
      <Text size="sm" c="dimmed"><Rich text={t('update.commands')} /></Text>
    </Stack>
  );
}

/** The update restarts the router and the Hub, so this asks for its log again and again and waits them out. */
function UpdateWindow() {
  const { t } = useTranslation();
  const [seen, setSeen] = useState(false), [over, setOver] = useState(false);
  const q = useQuery({ queryKey: ['update'], queryFn: ({ signal }) => api<{ running: boolean; log: string }>('update/status', undefined, signal), refetchInterval: over ? false : 2000, retry: false, gcTime: 0 });
  const d = q.data, code = /finished with exit code (\d+)/.exec(d?.log ?? '')?.[1];
  useEffect(() => { if (d?.running) setSeen(true); else if (d && (seen || code)) setOver(true); }, [d, seen, code]);
  const state = over ? (code === '0' ? 'done' : 'failed') : q.error ? 'waiting' : 'running';
  return (
    <EditorWindow title={t('update.window')}>
      <Stack>
        <Alert color={{ done: 'green', failed: 'red', waiting: 'yellow', running: 'blue' }[state]}>
          <Group justify="space-between"><Text size="sm">{t(`update.state.${state}`)}</Text>{state === 'done' && <Button size="compact-sm" onClick={() => location.reload()}>{t('update.reload')}</Button>}</Group>
        </Alert>
        <LogBox text={d?.log ?? ''} empty={t('update.noOutput')} />
      </Stack>
    </EditorWindow>
  );
}
registerWindow('update', UpdateWindow, true);

export function Alerts() {
  const { t } = useTranslation();
  const q = useHub(), n = q.data?.notify;
  if (!n) return <Wait error={q.error} />;
  return (
    <Stack>
      <Lead text={t('alerts.lead')} />
      <Card withBorder maw={716}><Stack gap={6}>
        <Line label={t('alerts.webhook')}><Badge variant="light" color={n.configured ? 'green' : 'gray'} tt="none">{n.configured ? n.format : t('alerts.off')}</Badge></Line>
        <Line label={t('alerts.last')}>{n.last_delivery ?? t('alerts.none')}</Line>
        {n.last_error && <><Text size="sm" c="red">{t('alerts.failed')}</Text><Details text={n.last_error} /></>}
      </Stack></Card>
      <Text size="sm" c="dimmed"><Rich text={t('alerts.setUp')} /></Text>
    </Stack>
  );
}

export function Support() {
  const { t } = useTranslation();
  const editor = useEditor();
  return (
    <Stack>
      <Lead text={t('debug.lead')} />
      <Option id="report"><Button onClick={() => editor.open('debug-report', 'report')}>{t('debug.open')}</Button></Option>
    </Stack>
  );
}
