import { Alert, Center, Loader } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { reason } from '../app/api';
import { EditorWindow } from './EditorStack';

/** Loading, or why it failed. */
export function Wait({ error }: { error?: unknown }) {
  const { t } = useTranslation();
  return error ? <Alert color="red" title={t('common.notLoaded')}>{reason(error)}</Alert> : <Center py="md"><Loader size="sm" /></Center>;
}
/** A window whose item isn't here yet. `gone`: it was loaded and there is no such item. */
export function WaitWindow({ title, error, gone }: { title: string; error?: unknown; gone?: boolean }) {
  const { t } = useTranslation();
  return <EditorWindow title={title}>{gone ? <Alert color="orange">{t('common.gone')}</Alert> : <Wait error={error} />}</EditorWindow>;
}
