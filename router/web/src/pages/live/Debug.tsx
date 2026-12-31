import { Alert, Button, Group, Select, Stack, Text } from '@mantine/core';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../app/api';
import { useApi } from '../../app/data';
import { EditorWindow, registerWindow } from '../../kit/EditorStack';
import { download, useFormat } from '../../kit/format';
import { attempt, copy } from '../../kit/notify';
import { CodeArea, Lead } from '../../kit/parts';
import { Wait } from '../../kit/Wait';

/** The state and the errors of all services as one text to paste to Claude. */
function DebugReport() {
  const { t } = useTranslation();
  const fmt = useFormat(), [range, setRange] = useState('auto'), [file, setFile] = useState(''), [busy, setBusy] = useState(false), [cleared, setCleared] = useState(false);
  const q = useApi<{ report: string; since: number; described: string }>('debug', `debug?window=${range}${file ? `&attach=${file}` : ''}`), d = q.data;
  const pick = (v: string | null) => { if (v) { setRange(v); setFile(''); setCleared(false); } };
  const logs = async () => {
    setBusy(true);
    await attempt(async () => {
      const f = await api<{ filename: string; content: string }>(`debug/logfile?window=${range}`);
      download(f.filename, f.content);
      setFile(f.filename); // the report then points to the file instead of repeating it
    }, t('debug.downloaded'));
    setBusy(false);
  };
  const clear = async () => { await copy(d!.report); if (await attempt(() => api('debug/reset', {}))) setCleared(true); };
  return (
    <EditorWindow title={t('f.report')}><Stack>
      <Lead text={t('debug.windowLead')} />
      <Group align="flex-end">
        <Select label={t('usage.range')} w={370} allowDeselect={false} value={range} onChange={pick} data={['auto', '15m', '1h', '6h', '24h', 'reset', '7d'].map((v) => ({ value: v, label: t(`debug.range.${v}`) }))} />
        <Button disabled={!d} onClick={() => void copy(d!.report)}>{t('common.copy')}</Button>
        <Button variant="light" disabled={!d || cleared} onClick={() => void clear()}>{t('debug.copyClear')}</Button>
        <Button variant="light" loading={busy} onClick={() => void logs()}>{t('debug.logs')}</Button>
      </Group>
      {cleared && <Alert color="green">{t('debug.cleared')}</Alert>}
      {file && <Alert color="blue">{t('debug.attach', { name: file })}</Alert>}
      {!d ? <><Text size="sm" c="dimmed">{t('debug.collecting')}</Text><Wait error={q.error} /></> : <>
        <Text size="sm" c="dimmed">{t('debug.covers', { range: d.described, from: fmt.dateTime(d.since * 1000) })}</Text>
        <CodeArea readOnly aria-label={t('f.report')} value={d.report} minRows={12} maxRows={24} />
      </>}
    </Stack></EditorWindow>
  );
}
registerWindow('debug-report', DebugReport, true);
