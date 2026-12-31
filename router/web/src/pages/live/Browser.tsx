import { Alert, Button, Checkbox, Group, PasswordInput, Stack, Switch, Text } from '@mantine/core';
import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { reason, startJob, wsUrl } from '../../app/api';
import { EditorWindow, registerWindow, type EditorProps } from '../../kit/EditorStack';
import { failed } from '../../kit/notify';
import { Details, Lead, LogBox, useLines } from '../../kit/parts';
import { useJob } from './Job';

interface Rfb extends EventTarget { scaleViewport: boolean; viewOnly: boolean; focus: () => void; disconnect: () => void; sendKey: (keysym: number, code: string | null, down?: boolean) => void }

/** The virtual screen of the server, over VNC. noVNC comes from the server's own files. */
function Screen({ rfb, viewOnly }: { rfb: RefObject<Rfb | null>; viewOnly: boolean }) {
  const { t } = useTranslation();
  const box = useRef<HTMLDivElement>(null), only = useRef(viewOnly), [wrong, setWrong] = useState<string>();
  only.current = viewOnly;
  useEffect(() => { if (rfb.current) rfb.current.viewOnly = viewOnly; }, [rfb, viewOnly]);
  useEffect(() => {
    let gone = false;
    const url = new URL('hub/static/novnc/core/rfb.js', location.href).href;
    void (import(/* @vite-ignore */ url) as Promise<{ default: new (el: HTMLElement, url: string) => Rfb }>).then(({ default: RFB }) => {
      if (gone || !box.current) return;
      const it = new RFB(box.current, wsUrl('vnc'));
      it.scaleViewport = true;
      it.viewOnly = only.current;
      it.addEventListener('disconnect', (e) => { if (!gone) setWrong((e as CustomEvent<{ clean: boolean }>).detail.clean ? t('browser.ended') : t('browser.noScreen')); });
      rfb.current = it;
    }).catch((e) => { if (!gone) setWrong(reason(e)); });
    return () => { gone = true; rfb.current?.disconnect(); rfb.current = null; };
  }, [rfb, t]);
  return <>{wrong && <Alert color="orange">{wrong}</Alert>}<div ref={box} className="ui-screen" /></>;
}

/**
 * Types text into the screen as key presses, for passwords that are hard to type there. It goes only
 * over the VNC connection, the field is emptied at once and nothing is kept.
 */
function TypeBox({ rfb, before }: { rfb: RefObject<Rfb | null>; before?: () => void }) {
  const { t } = useTranslation();
  const [text, setText] = useState(''), [enter, setEnter] = useState(false), [busy, setBusy] = useState(false);
  const send = async () => {
    const it = rfb.current, all = text;
    if (!it || !all) return;
    setText('');
    setBusy(true);
    before?.();
    it.viewOnly = false;
    it.focus();
    const press = (key: number, code: string | null) => { it.sendKey(key, code, true); it.sendKey(key, code, false); };
    for (const c of all) {
      const code = c.codePointAt(0)!;
      // Latin-1 characters are their own X keysym; every other is 0x01000000 and its code point.
      press((code >= 0x20 && code <= 0x7e) || (code >= 0xa0 && code <= 0xff) ? code : 0x01000000 + code, null);
      await new Promise((r) => setTimeout(r, 15));
    }
    if (enter) press(0xff0d, 'Enter');
    setBusy(false);
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); void send(); }}><Group gap="sm" align="center">
      <PasswordInput style={{ flex: '1 1 260px' }} autoComplete="new-password" spellCheck={false} aria-label={t('browser.type')} placeholder={t('browser.type')} value={text} onChange={(e) => setText(e.currentTarget.value)} />
      <Checkbox label={t('browser.enter')} checked={enter} onChange={(e) => setEnter(e.currentTarget.checked)} />
      <Button type="submit" variant="light" loading={busy} disabled={!text}>{t('browser.send')}</Button>
    </Group><Text size="xs" c="dimmed" mt={4}>{t('browser.typeHint')}</Text></form>
  );
}

function BrowserWindow() {
  const { t } = useTranslation();
  const rfb = useRef<Rfb>(null), [only, setOnly] = useState(true);
  return (
    <EditorWindow title={t('browser.title')}><Stack>
      <Lead text={t('browser.lead')} />
      <Screen rfb={rfb} viewOnly={only} />
      <Switch label={t('browser.viewOnly')} checked={only} onChange={(e) => setOnly(e.currentTarget.checked)} />
      <TypeBox rfb={rfb} before={() => setOnly(false)} />
    </Stack></EditorWindow>
  );
}
registerWindow('browser', BrowserWindow, true);

/** Signing in to Google once, in a browser profile that thoth keeps. */
function LoginWindow({ id, onSaved }: EditorProps) {
  const { t } = useTranslation();
  const rfb = useRef<Rfb>(null), [jobId, setJobId] = useState<string | null>(null), [read, setRead] = useState(false), [wrong, setWrong] = useState<string>();
  const job = useJob(jobId, (ok) => { if (ok) onSaved?.(id!); }, 1500);
  // React runs effects twice while developing; one sign-in is enough.
  const begun = useRef(false);
  useEffect(() => { if (begun.current) return; begun.current = true; startJob({ action: 'browser-login', name: id }).then((j) => setJobId(j.id), (e) => setWrong(reason(e))); }, [id]);
  // Closing before the end closes the browser on the server too.
  const cancel = useRef(() => {});
  cancel.current = () => { if (jobId && job.running) void job.cancel().catch(() => {}); };
  useEffect(() => () => cancel.current(), []);
  const ready = useCallback(() => { setRead(true); job.answer('').catch((e) => { setRead(false); failed(e); }); }, [job]);
  const [color, state] = !job.running ? (job.ok ? ['green', t('browser.signedIn')] : ['red', t('browser.stopped')]) : read ? ['blue', t('browser.reading')] : ['blue', t('browser.waiting')];
  return (
    <EditorWindow title={t('browser.loginTitle', { name: id })} footer={job.running && jobId && <Button loading={read} onClick={ready}>{t('browser.ready')}</Button>}><Stack>
      <Lead text={t('browser.loginLead')} />
      {wrong ? <Alert color="red">{wrong}</Alert> : <Alert color={color} role="status">{state}</Alert>}
      {jobId && job.running && <><Screen rfb={rfb} viewOnly={false} /><TypeBox rfb={rfb} /></>}
      {job.text && <Details text={job.text.slice(-4000)} />}
      <Text size="sm" c="dimmed">{t('browser.blocked')}</Text>
    </Stack></EditorWindow>
  );
}
registerWindow('browser-login', LoginWindow, true);

function McpLog({ id }: EditorProps) {
  const { t } = useTranslation();
  const log = useLines(`mcp/${encodeURIComponent(id!)}/logs`);
  return <EditorWindow title={t('mcp.logOf', { name: id })}><Stack gap="xs"><Text size="xs" c="dimmed">{log.live ? t('service.following') : t('service.reconnecting')}</Text><LogBox text={log.text} empty={t('service.noLog')} /></Stack></EditorWindow>;
}
registerWindow('mcp-log', McpLog, true);
