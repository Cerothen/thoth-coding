import { Badge, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { useApi } from '../app/data';
import type { LiveRequest } from '../app/types';
import { DataTable } from '../kit/DataTable';
import { useFormat } from '../kit/format';
import { Lead, TwoLines } from '../kit/parts';
import { Wait } from '../kit/Wait';
import { sender, stopRequests } from './requestParts';

/** The requests that the router is answering now. */
export function Running() {
  const { t } = useTranslation();
  const fmt = useFormat(), q = useApi<{ live: LiveRequest[] }>('running', 'requests?limit=1', { every: 2000 });
  const stop = async (rows: LiveRequest[]) => { for (const r of rows) if (!r.stopping) await stopRequests({ id: r.id }); };
  if (q.error && !q.data) return <Wait error={q.error} />;
  return (
    <Stack>
      <Lead text={t('request.runningLead')} />
      <DataTable<LiveRequest> rows={q.data?.live ?? []} loading={!q.data} id={(r) => String(r.id)} sort="-seconds" empty={t('request.nothingRunning')}
        quick={(r) => (r.stopping ? undefined : { label: t('service.stop'), onClick: () => void stop([r]) })} actions={[]}
        bulk={[{ label: t('service.stop'), onClick: (r) => void stop(r) }]}
        columns={[
          { key: 'client', title: t('f.client'), card: 'title', filter: 'select', value: (r) => r.client, render: (r) => <TwoLines note={sender(r, t)}>{`${r.client} · ${r.id}`}</TwoLines> },
          { key: 'route', title: t('request.route'), card: 'line', value: (r) => r.target || r.alias },
          { key: 'seconds', title: t('request.time'), card: 'line', value: (r) => r.seconds, render: (r) => fmt.seconds(r.seconds) },
          { key: 'reply', title: t('request.reply'), card: 'line', noSort: true, value: (r) => r.reply, render: (r) => (r.stopping ? <Badge variant="light" color="yellow">{t('request.stopping')}</Badge> : <Text size="xs" lineClamp={3} component="div" style={{ overflowWrap: 'anywhere' }}>{r.reply || t('request.firstWords')}</Text>) },
        ]} />
    </Stack>
  );
}
