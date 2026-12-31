import { Alert, Button, Card, Group, SimpleGrid, Stack, Text, Title, UnstyledButton } from '@mantine/core';
import { useNavigate } from '@tanstack/react-router';
import { useTranslation } from 'react-i18next';
import { reload } from '../app/api';
import { useAgents, useHub, useMcp } from '../app/data';
import { useTroubles, type Trouble } from '../app/troubles';
import { useEditor } from '../kit/EditorStack';
import { useFormat } from '../kit/format';
import { runJob } from '../kit/jobs';
import { Bar, Details } from '../kit/parts';
import { Wait } from '../kit/Wait';
import { ServiceCard } from './ServiceCard';
import { useServiceActions } from './serviceActions';

function Tile({ page, title, value, note, full, good, bad }: { page: string; title: string; value: string; note: string; full?: number; good?: number; /** Colour of the rest of the bar. */ bad?: string }) {
  const nav = useNavigate();
  return (
    <UnstyledButton onClick={() => void nav({ to: '/$page', params: { page } })}>
      <Card withBorder h="100%">
        <Text size="sm" c="dimmed">{title}</Text>
        <Title order={2} style={{ overflowWrap: 'anywhere' }}>{value}</Title>
        {full !== undefined && good !== undefined && <Bar label={note} full={full} parts={[{ value: good, color: bad === 'blue' ? 'blue' : 'green' }, { value: bad === 'blue' ? 0 : full - good, color: 'red' }]} />}
        <Text size="xs" c="dimmed" mt={4}>{note}</Text>
      </Card>
    </UnstyledButton>
  );
}

function Fix({ x }: { x: Trouble }) {
  const { t } = useTranslation();
  const editor = useEditor(), act = useServiceActions();
  if (x.fix === 'reauth') return <Button size="compact-sm" onClick={() => void runJob(editor.open, { action: 'reauth', name: x.item }, () => reload('hub', 'routing'))}>{t('provider.reauth')}</Button>;
  if (x.fix === 'gpu') return <Button size="compact-sm" onClick={() => void act('restart', ['ollama'])}>{t('service.restart')}</Button>;
  if (x.fix === 'mcp') return <Button size="compact-sm" variant="light" onClick={() => editor.open('mcp-log', x.item!)}>{t('mcp.log')}</Button>;
  return <Button size="compact-sm" variant="light" onClick={() => editor.open(x.kind!, x.item!)}>{t('common.open')}</Button>;
}

export function Overview() {
  const { t } = useTranslation();
  const fmt = useFormat(), editor = useEditor(), troubles = useTroubles();
  const q = useHub(), d = q.data, mcp = useMcp().data?.servers, agents = useAgents().data?.agents;
  if (!d) return <Wait error={q.error} />;
  const probed = d.services.filter((s) => s.probe), up = probed.filter((s) => s.health?.ok).length;
  const providers = d.credentials.providers, fine = providers.filter((p) => p.state !== 'failing' && p.state !== 'expiring').length;
  const sum = (k: 'requests' | 'errors' | 'input_tokens' | 'output_tokens') => d.usage.rows.reduce((n, r) => n + r[k], 0);
  const gpu = d.health.gpu, gib = (mb: number) => fmt.number(Math.round(mb / 102.4) / 10), loaded = d.health.ollama_loaded ?? [];
  const well = mcp?.filter((m) => m.state !== 'failing').length ?? 0;
  const share = (n: number, all: number) => t('overview.share', { n: fmt.number(n), all: fmt.number(all) });
  return (
    <Stack>
      {q.error && <Alert color="orange">{t('common.stale')}</Alert>}
      {troubles.length > 0 && (
        <Card withBorder>
          <Title order={5} mb="xs">{t('overview.attention')}</Title>
          <Stack gap="xs">{troubles.map((x) => (
            <Group key={x.id} justify="space-between" align="flex-start">
              <div style={{ flex: 1, minWidth: 200 }}><Text size="sm">{x.text}</Text>{x.detail && <Details text={x.detail} />}</div>
              <Fix x={x} />
            </Group>
          ))}</Stack>
        </Card>
      )}
      {providers.length === 0 && (
        <Card withBorder>
          <Title order={5} mb="xs">{t('overview.start')}</Title>
          <Group justify="space-between"><Text size="sm">{t('overview.startText')}</Text><Button onClick={() => editor.open('provider', null)}>{t('kind.provider.new')}</Button></Group>
        </Card>
      )}
      <SimpleGrid cols={{ base: 1, xs: 2, md: 3, lg: 5 }}>
        <Tile page="providers" title={t('nav.providers')} value={share(fine, providers.length)} note={providers.length ? t('overview.signedIn') : t('overview.noProviders')} full={providers.length} good={fine} />
        <Tile page="usage" title={t('overview.requests')} value={fmt.number(sum('requests'))} note={t('overview.requestsNote', { errors: fmt.number(sum('errors')), tokens: fmt.short(sum('input_tokens') + sum('output_tokens')) })} />
        <Tile page="routing" title={t('overview.gpu')} value={gpu ? t('overview.gib', { n: gib(gpu.memory_used_mb), all: gib(gpu.memory_total_mb) }) : '–'} note={loaded.length ? t('overview.loaded', { names: loaded.map((m) => m.name).join(', ') }) : t('overview.notLoaded')} full={gpu?.memory_total_mb} good={gpu?.memory_used_mb} bad="blue" />
        <Tile page="agents" title={t('nav.agents')} value={agents ? fmt.number(agents.filter((a) => !a.removed).length) : '…'} note={t('overview.agents')} />
        <Tile page="mcp" title={t('nav.mcp')} value={mcp ? share(well, mcp.length) : '…'} note={t('overview.mcp')} full={mcp?.length} good={well} />
      </SimpleGrid>
      <Group justify="space-between"><Title order={4}>{t('nav.services')}</Title><Text size="sm" c="dimmed">{t('overview.answering', { n: up, all: probed.length })}</Text></Group>
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>{d.services.map((s) => <ServiceCard key={s.name} s={s} version={d.versions[s.component]} />)}</SimpleGrid>
    </Stack>
  );
}
