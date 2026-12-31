import { Badge, Button, Card, Group, Radio, Stack, Text, TextInput, Title } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { reload, startJob } from '../app/api';
import { useApi, useHub } from '../app/data';
import { useConfirm } from '../kit/Confirm';
import { EditorWindow, registerWindow, useEditor, type EditorProps } from '../kit/EditorStack';
import { useFormat } from '../kit/format';
import { runJob } from '../kit/jobs';
import { Option } from '../kit/Option';
import { Bar, Lead, Line } from '../kit/parts';
import { useDraft } from '../kit/useDraft';
import { Wait, WaitWindow } from '../kit/Wait';

interface Local { model: string; default: string; context?: number | string; suggestions: { tag: string; size: string; note: string }[]; fits?: Record<string, { context: number }> }
const useLocal = () => useApi<Local>('ollama', 'ollama/model');
const OTHER = 'other';

/** The local model that hands out the work, and the graphics card it runs on. */
export function Coordinator() {
  const { t } = useTranslation();
  const editor = useEditor(), confirm = useConfirm(), fmt = useFormat();
  const q = useLocal(), d = q.data, health = useHub().data?.health, gpu = health?.gpu, loaded = health?.ollama_loaded ?? [];
  const fit = async () => {
    if (await confirm({ title: t('local.fitTitle'), body: t('local.fitText'), confirmLabel: t('local.fitGo') })) await runJob(editor.open, { action: 'ollama-fit' }, () => reload('ollama', 'hub'));
  };
  if (!d) return <Wait error={q.error} />;
  const mib = (n: number) => fmt.number(Math.round(n / 102.4) / 10), used = gpu ? t('overview.gib', { n: mib(gpu.memory_used_mb), all: mib(gpu.memory_total_mb) }) : '';
  return (
    <Stack>
      <Lead text={t('local.lead')} />
      <Card withBorder maw={716}>
        <Title order={5} mb="xs">{t('f.localModel')}</Title>
        <Stack gap={6}>
          <Line label={t('f.model')}><Group gap={6} justify="flex-end">{d.model}{d.model === d.default && <Badge size="sm" variant="light" color="gray" tt="none">{t('alias.default')}</Badge>}</Group></Line>
          {d.context && <Line label={t('f.context')}>{fmt.number(Number(d.context))}</Line>}
          <Line label={t('local.inMemory')}>{loaded.map((m) => t('local.onGpu', { name: m.name, n: m.gpu_pct })).join(', ') || t('overview.notLoaded')}</Line>
          {gpu ? <><Line label={gpu.name}>{used}</Line><Bar label={used} full={gpu.memory_total_mb} parts={[{ value: gpu.memory_used_mb, color: 'blue' }]} /><Line label={t('local.busy')}>{`${fmt.number(gpu.utilization_pct)} %`}</Line></> : <Line label={t('overview.gpu')}>{t('local.noGpu')}</Line>}
          <Group gap="xs" mt="xs">
            <Option id="model"><Button onClick={() => editor.open('local-model', 'ollama')}>{t('local.change')}</Button></Option>
            <Option id="context"><Button variant="light" title={t('local.fitHint')} onClick={() => void fit()}>{t('local.fit')}</Button></Option>
          </Group>
        </Stack>
      </Card>
    </Stack>
  );
}

function Pick({ now, ...p }: EditorProps & { now: Local }) {
  const { t } = useTranslation();
  const fmt = useFormat(), listed = now.suggestions.some((m) => m.tag === now.model);
  const { d, set, text, window } = useDraft({ ...p, onSaved: () => reload('ollama', 'hub', 'routing') }, { pick: listed ? now.model : OTHER, tag: listed ? '' : now.model }, {
    title: t('f.localModel'), check: (x) => { const m = x.pick === OTHER ? x.tag.trim() : x.pick; return { tag: !m ? 'modelTag' : m === now.model ? 'sameModel' : '' }; },
    save: (x) => startJob({ action: 'ollama-model', model: x.pick === OTHER ? x.tag.trim() : x.pick }),
  });
  return (
    <EditorWindow {...window} saveLabel={t('local.use')}>
      <Radio.Group value={d.pick} onChange={(pick) => set({ pick })} description={t('local.pickHint')}>
        <Stack gap="sm" mt="sm">
          {now.suggestions.map((m) => <Radio key={m.tag} value={m.tag} label={`${m.tag} · ${m.size}${m.tag === now.model ? ` · ${t('local.now')}` : ''}`} description={`${m.note}${now.fits?.[m.tag] ? ` ${t('local.largest', { n: fmt.number(now.fits[m.tag].context) })}` : ''}`} />)}
          <Radio value={OTHER} label={t('local.other')} />
        </Stack>
      </Radio.Group>
      {d.pick === OTHER && <TextInput mt="xs" label={t('local.tag')} placeholder={'qwen3:8b'} {...text('tag')} />}
      <Text size="xs" c="dimmed" mt="sm">{t('local.pause')}</Text>
    </EditorWindow>
  );
}
function LocalModel(p: EditorProps) {
  const { t } = useTranslation();
  const q = useLocal();
  return q.data ? <Pick {...p} now={q.data} /> : <WaitWindow title={t('f.localModel')} error={q.error} />;
}
registerWindow('local-model', LocalModel);
