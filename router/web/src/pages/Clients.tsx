import { Card, SimpleGrid, Stack, Title } from '@mantine/core';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useHub } from '../app/data';
import { Lead, Line, Rich } from '../kit/parts';
import { Wait } from '../kit/Wait';

const Block = ({ title, children }: { title: string; children: ReactNode }) => <Card withBorder><Title order={5} mb="xs">{title}</Title><Stack gap={6}>{children}</Stack></Card>;
const Code = ({ label, text }: { label: string; text: string }) => <Line label={label}><Rich text={`\`${text}\``} /></Line>;

/** What to fill in where, to use Thoth from another program. */
export function Clients() {
  const { t } = useTranslation();
  const q = useHub(), base = `http://${location.hostname}:4000`;
  if (!q.data) return <Wait error={q.error} />;
  return (
    <Stack>
      <Lead text={t('client.lead')} />
      <SimpleGrid cols={{ base: 1, md: 2 }}>
        <Block title={t('client.anthropic')}>
          <Code label={t('f.baseUrl')} text={base} />
          <Line label={t('client.variables')}><Rich text={'`ANTHROPIC_BASE_URL` `ANTHROPIC_AUTH_TOKEN`'} /></Line>
          <Code label={t('f.model')} text={'thoth-coordinator'} />
        </Block>
        <Block title={t('client.openai')}>
          <Code label={t('f.baseUrl')} text={`${base}/v1`} />
          <Code label={t('client.models')} text={'GET /v1/models'} />
        </Block>
        <Block title={t('client.ports')}>{(q.data.setup.ports ?? []).map((p) => <Code key={p.name} label={p.name} text={String(p.port)} />)}</Block>
      </SimpleGrid>
    </Stack>
  );
}
