import { ActionIcon, Anchor, Badge, Button, Group, SegmentedControl, Stack, Text } from '@mantine/core';
import { IconCopy } from '@tabler/icons-react';
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { at, reload } from '../app/api';
import { useApi, useHub } from '../app/data';
import { controllable, door, doorUrl, linkUrl, portUrl } from '../app/links';
import type { Service } from '../app/types';
import { useConfirm } from '../kit/Confirm';
import { EditorWindow, registerEditor, useEditor, type EditorProps } from '../kit/EditorStack';
import { FormTabs } from '../kit/FormTabs';
import { runJob } from '../kit/jobs';
import { copy } from '../kit/notify';
import { Option } from '../kit/Option';
import { Lead, Line, LogBox, Pre, useLines } from '../kit/parts';
import { Wait, WaitWindow } from '../kit/Wait';
import { useServiceActions } from './serviceActions';

interface Full { unit?: string; status: Record<string, string>; secrets: Record<string, string>; files: { path: string; role: string; missing?: boolean; listing?: string[]; content?: string; truncated?: boolean }[] }
const Out = ({ href, children = href, file }: { href: string; children?: ReactNode; file?: string }) => <Anchor inherit href={href} {...(file ? { download: file } : { target: '_blank', rel: 'noopener' })}>{children}</Anchor>;

function Facts({ s, version, d }: { s: Service; version?: string; d: Full }) {
  const { t } = useTranslation();
  const st = d.status, main = door(s), mem = Number(st.MemoryCurrent);
  return (
    <Stack gap={6} maw={716}>
      <Lead text={s.purpose} />
      {st.ActiveState && <Line label={t('f.status')}><Badge variant="light" tt="none" color={st.ActiveState === 'active' ? 'green' : st.ActiveState === 'failed' ? 'red' : 'yellow'}>{`${st.ActiveState} (${st.SubState})`}</Badge></Line>}
      {st.ActiveEnterTimestamp && <Line label={t('service.since')}>{st.ActiveEnterTimestamp}</Line>}
      {mem > 0 && mem < 1e15 && <Line label={t('service.memory')}>{`${(mem / 1048576).toFixed(0)} MiB`}</Line>}
      {!!Number(st.NRestarts) && <Line label={t('service.restarts')}>{st.NRestarts}</Line>}
      <Line label={t('f.version')}>{version ?? '–'}</Line>
      {main && <Line label={t('common.open')}><Out href={doorUrl(main.https!)} /></Line>}
      {s.port && s.public && <Line label={main ? t('service.port') : t('common.open')}><Out href={portUrl(s)} /></Line>}
      {(s.links ?? []).filter((l) => l !== main).map((l) => {
        const url = linkUrl(s, l);
        return <Line key={l.label} label={l.label}>{url ? <Out href={url} file={l.hub && (l.file ?? 'thoth.crt')}>{l.hub ? t('common.download') : url}</Out> : t('service.localOnly', { address: `${s.bind}:${s.port}${l.path}` })}{l.note && <Text size="xs" c="dimmed">{l.note}</Text>}</Line>;
      })}
      {s.login && <Line label={t('service.login')}>{s.login}</Line>}
      {s.docs && <Line label={t('mcp.docs')}><Out href={s.docs} /></Line>}
    </Stack>
  );
}

function Network({ s }: { s: Service }) {
  const { t } = useTranslation();
  const editor = useEditor(), confirm = useConfirm();
  const listen = async (mode: string) => {
    if (mode === 'all' && !await confirm({ title: t('service.exposeTitle', { name: s.title }), body: s.name === 'ollama' ? t('service.exposeOllama') : t('service.exposeText', { port: s.port }), confirmLabel: t('service.expose') })) return;
    await runJob(editor.open, { action: 'expose', service: s.name, mode }, () => reload('hub', 'services'));
  };
  return (
    <Stack gap="sm">
      <Option id="network"><SegmentedControl aria-label={t('f.network')} value={s.listen ?? 'default'} onChange={(v) => void listen(v)} data={[{ value: 'default', label: t('service.netDefault', { address: s.listen_default ?? '' }) }, { value: 'local', label: t('service.netLocal') }, { value: 'all', label: t('service.netAll') }]} /></Option>
      <Lead text={t('service.listens', { address: `${s.bind}:${s.port}` })} />
    </Stack>
  );
}

function Commands({ s }: { s: Service }) {
  const { t } = useTranslation();
  const unit = controllable(s) && s.unit;
  const rows = [
    ...(unit ? [[t('f.status'), `systemctl status ${unit}`], [t('service.restart'), `thoth restart ${s.name}`], [t('service.stop'), `systemctl stop ${unit}`], [t('service.log'), `thoth logs ${s.name}`]] : []),
    [t('f.version'), 'thoth status'], [t('f.update'), `thoth update --only ${s.component}`], [t('service.rollback'), `thoth rollback ${s.component}`],
  ];
  return <Stack gap={6} maw={716}><Lead text={t('service.commandsLead')} />{rows.map(([k, v]) => <Line key={k} label={k}><Group gap={4} justify="flex-end" wrap="nowrap"><Text span inherit ff="monospace">{v}</Text><ActionIcon variant="subtle" aria-label={t('common.copy')} onClick={() => void copy(v)}><IconCopy size={16} /></ActionIcon></Group></Line>)}</Stack>;
}

function ServiceDetails(p: EditorProps) {
  const { t } = useTranslation();
  const act = useServiceActions(), hub = useHub(), [shown, setShown] = useState(false);
  const s = hub.data?.services.find((x) => x.name === p.id), q = useApi<Full>('services', `services/${at(p.id!)}${shown ? '?reveal=true' : ''}`, { every: shown ? false : 3000 }), d = q.data;
  const log = useLines(controllable(s) ? `services/${at(p.id!)}/logs` : null);
  if (!s) return <WaitWindow title={p.id!} error={hub.error} gone={!!hub.data} />;
  const secrets = Object.entries(d?.secrets ?? {}), wait = <Wait error={q.error} />;
  return (
    <EditorWindow title={s.title} footer={controllable(s) && <Group gap="xs">{(['restart', 'start', 'stop'] as const).map((a) => <Button key={a} variant="light" color={a === 'stop' ? 'red' : undefined} onClick={() => void act(a, [s.name])}>{t(`service.${a}`)}</Button>)}</Group>}>
      <FormTabs tabs={[
        { id: 'general', label: t('editor.general'), body: d ? <Facts s={s} version={hub.data?.versions[s.component]} d={d} /> : wait },
        ...(controllable(s) ? [{ id: 'log', label: t('service.log'), body: <Stack gap="xs"><Text size="xs" c="dimmed">{log.live ? t('service.following') : t('service.reconnecting')}</Text><LogBox text={log.text} empty={t('service.noLog')} /></Stack> }] : []),
        ...(s.port ? [{ id: 'network', label: t('f.network'), body: <Network s={s} /> }] : []),
        { id: 'secrets', label: t('f.secrets'), body: d ? (
          <Stack gap="xs" maw={716}>
            <Option id="secrets"><Button variant="light" disabled={!secrets.length && !d.files.length} onClick={() => setShown(!shown)}>{shown ? t('service.hide') : t('service.reveal')}</Button></Option>
            {!secrets.length && <Lead text={t('service.noSecrets')} />}
            {secrets.map(([k, v]) => <Line key={k} label={k}><Group gap={4} justify="flex-end" wrap="nowrap"><Text span inherit ff="monospace">{v}</Text>{shown && <ActionIcon variant="subtle" aria-label={t('common.copy')} onClick={() => void copy(v)}><IconCopy size={16} /></ActionIcon>}</Group></Line>)}
          </Stack>
        ) : wait },
        { id: 'files', label: t('service.files'), body: d ? <Stack gap="sm">{d.files.length === 0 && <Lead text={t('service.noFiles')} />}{d.files.map((f) => (
          <div key={f.path}><Text size="sm" fw={600} mb={4}>{f.path}</Text>{f.missing ? <Lead text={t('service.fileMissing')} /> : <Pre max={400} text={f.listing ? f.listing.join('\n') || t('service.emptyFolder') : `${f.content ?? ''}${f.truncated ? `\n… ${t('service.cut')}` : ''}`} />}</div>
        ))}</Stack> : wait },
        { id: 'commands', label: t('service.commands'), body: <Commands s={s} /> },
      ]} />
    </EditorWindow>
  );
}
registerEditor('service', ServiceDetails, true);
