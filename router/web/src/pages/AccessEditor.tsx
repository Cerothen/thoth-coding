import { Autocomplete, Stack } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { useAccess, splitAccess } from '../app/data';
import type { Access } from '../app/types';
import { info } from '../help/help';
import { EditorWindow, registerEditor, type EditorProps } from '../kit/EditorStack';
import { useDraft } from '../kit/useDraft';
import { WaitWindow } from '../kit/Wait';
import { changesOf, draftOf, saveAccess } from './access';
import { AccessFields } from './AccessFields';

function Form({ d: all, ...p }: EditorProps & { d: Access }) {
  const { t } = useTranslation();
  const start = draftOf(all, p.id), name = p.id && (splitAccess(p.id)[1] || t('access.everyone'));
  const { d, set, error, window } = useDraft(p, { model: '', access: start }, {
    title: name ? t('access.of', { name }) : t('kind.access.new'),
    check: (x) => ({ model: p.id || x.model.trim() ? '' : 'model', access: !p.id && !Object.keys(changesOf(x.access, start)).length ? 'oneSetting' : '' }),
    save: async (x) => saveAccess([[p.id ?? `models:${x.model.trim()}`, changesOf(x.access, start)]]),
  });
  return (
    <EditorWindow {...window}>
      <Stack gap="sm">
        {!p.id && <Autocomplete {...info('accessModel', t('f.model'))} required data-autofocus data={all.models.filter((m) => m !== all.coordinator && !all.settings.models[m])} value={d.model} onChange={(model) => set({ model })} error={error('model')} />}
        <AccessFields d={all} inherits={p.id !== 'default:'} value={d.access} onChange={(access) => set({ access })} />
      </Stack>
    </EditorWindow>
  );
}
function AccessEditor(p: EditorProps) {
  const { t } = useTranslation();
  const q = useAccess();
  return q.data ? <Form {...p} d={q.data} /> : <WaitWindow title={t('f.access')} error={q.error} />;
}
registerEditor('access', AccessEditor);
