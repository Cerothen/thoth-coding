import { notifications } from '@mantine/notifications';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Job } from '../app/api';
import { useEditor, type EditorProps } from './EditorStack';
import { showJob } from './jobs';
import { done, failed } from './notify';

type Wrong<D> = Partial<Record<keyof D, string>>;
interface Rules<D> {
  title: string;
  /** Each wrong field with the code of its text `err.<code>`. */
  check?: (d: D) => Wrong<D>;
  /** Saves the item. With a job as answer, its window takes the place of the editor. */
  save: (d: D, changed: Partial<D>) => Promise<Job | void>;
  /** The id of the saved item, for the editor below that asked for a new one. */
  savedId?: (d: D) => string;
}
/** The draft of one item: what every editor does the same way. */
export function useDraft<D extends object>(p: EditorProps, first: D, { title, check = () => ({}), save, savedId }: Rules<D>) {
  const { t } = useTranslation();
  const editor = useEditor();
  const [start] = useState(first), [d, setD] = useState(first);
  const [left, setLeft] = useState<(keyof D)[]>([]), [refused, setRefused] = useState(false), [saving, setSaving] = useState(false);
  const wrong = check(d);
  const set = (x: Partial<D>) => setD((o) => ({ ...o, ...x }));
  const changed = Object.fromEntries(Object.entries(d).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(start[k as keyof D]))) as Partial<D>;
  /** An empty field is only wrong once Save was tried. */
  const error = (k: keyof D) => (wrong[k] && (refused || (left.includes(k) && d[k])) ? t(`err.${wrong[k] as string}`) : undefined);
  const onSave = async () => {
    const codes = [...new Set(Object.values(wrong) as string[])].filter(Boolean);
    if (codes.length) {
      setRefused(true);
      notifications.show({ title: t('editor.notSaved'), message: codes.slice(0, 5).map((w) => <div key={w}>{t(`err.${w}`)}</div>), color: 'red', autoClose: 10_000 });
      return;
    }
    setSaving(true);
    try {
      const job = await save(d, changed), saved = () => p.onSaved?.(savedId?.(d) ?? p.id ?? '');
      if (job) { showJob(editor.swap, job, saved); return; }
      done(t('common.saved'));
      saved();
      p.onClose();
    } catch (e) { failed(e); setSaving(false); }
  };
  return {
    d, set, error, changed,
    /** For a text field: value, change and the check on leaving it. */
    text: (k: keyof D) => ({ value: d[k] as string, error: error(k), onChange: (e: { currentTarget: { value: string } }) => set({ [k]: e.currentTarget.value } as Partial<D>), onBlur: () => setLeft((l) => (l.includes(k) ? l : [...l, k])) }),
    window: { title, dirty: Object.keys(changed).length > 0, saving, onSave: () => void onSave() },
  };
}
