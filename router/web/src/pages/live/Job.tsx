import { Alert, Button, Group, PasswordInput, Stack, TextInput } from '@mantine/core';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api, reason, reload } from '../../app/api';
import { EditorWindow, registerWindow, type EditorProps } from '../../kit/EditorStack';
import { jobTitle } from '../../kit/jobs';
import { failed } from '../../kit/notify';
import { LogBox } from '../../kit/parts';

interface Snap { output: string; offset: number; running: boolean; exit_code: number | null; secret_prompt?: boolean }
/** Follows a thoth command: its output, whether it runs and whether it asks for something secret. */
export function useJob(id: string | null, whenDone: (ok: boolean) => void, every = 700) {
  const [text, setText] = useState(''), [snap, setSnap] = useState<Snap>(), [lost, setLost] = useState<string>();
  const end = useRef(whenDone);
  end.current = whenDone;
  useEffect(() => {
    if (!id) return;
    let on = true, since = 0;
    const next = async () => {
      let wait = every;
      try {
        const s = await api<Snap>(`jobs/${id}?since=${since}`);
        if (!on) return;
        since = s.offset;
        if (s.output) setText((x) => x + s.output);
        setSnap(s);
        setLost(undefined);
        if (!s.running) { reload('hub'); end.current(s.exit_code === 0); return; }
      } catch (e) { if (!on) return; setLost(reason(e)); wait = 2000; }
      setTimeout(() => { if (on) void next(); }, wait);
    };
    void next();
    return () => { on = false; };
  }, [id, every]);
  const answer = (x: string) => api(`jobs/${id}/input`, { text: x });
  return { text, running: snap?.running ?? true, ok: snap?.exit_code === 0, code: snap?.exit_code, secret: !!snap?.secret_prompt, lost, answer, cancel: () => api(`jobs/${id}/cancel`, {}) };
}

function JobWindow({ id, onSaved }: EditorProps) {
  const { t } = useTranslation();
  const job = useJob(id, () => onSaved?.(id!)), [d, setD] = useState('');
  const send = () => { const x = d; setD(''); void job.answer(x).catch(failed); };
  // The browser of the person can't reach the server's localhost, so the address is brought over by hand.
  const signIn = job.running && /localhost|callback/i.test(job.text) && /https?:\/\//.test(job.text);
  const field = { style: { flex: 1 }, value: d, onChange: (e: { currentTarget: { value: string } }) => setD(e.currentTarget.value), autoComplete: 'off' };
  const [color, state] = job.lost ? ['yellow', t('job.lost')] : job.running ? ['blue', t('job.running')] : job.ok ? ['green', t('job.done')] : ['red', t('job.failed', { code: job.code })];
  return (
    <EditorWindow title={jobTitle(id!)} footer={job.running && <Button variant="light" color="red" onClick={() => void job.cancel().catch(failed)}>{t('job.stop')}</Button>}>
      <Stack>
        <Alert color={color} role="status">{state}</Alert>
        <LogBox text={job.text} empty={t('job.noOutput')} />
        {signIn && <Alert color="blue">{t('job.callback')}</Alert>}
        {job.running && <form onSubmit={(e) => { e.preventDefault(); send(); }}><Group gap="xs" wrap="nowrap">
          {job.secret ? <PasswordInput {...field} aria-label={t('job.secret')} placeholder={t('job.secret')} /> : <TextInput {...field} aria-label={t('job.answer')} placeholder={t('job.answer')} />}
          <Button type="submit">{t('job.send')}</Button>
        </Group></form>}
      </Stack>
    </EditorWindow>
  );
}
registerWindow('job', JobWindow, true);
