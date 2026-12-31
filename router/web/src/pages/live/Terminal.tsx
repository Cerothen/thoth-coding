import { Alert, Stack, Text } from '@mantine/core';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { reason, wsUrl } from '../../app/api';
import { EditorWindow, registerWindow } from '../../kit/EditorStack';

interface Term { rows: number; cols: number; loadAddon: (a: unknown) => void; open: (el: HTMLElement) => void; write: (x: string | Uint8Array) => void; focus: () => void; dispose: () => void; onData: (f: (x: string) => void) => void }
interface Fit { fit: () => void }
declare global { interface Window { Terminal?: new (o: object) => Term; FitAddon?: { FitAddon: new () => Fit } } }

/** xterm.js comes from the server's own files, installed with the router. */
function load(tag: 'script' | 'link', at: string) {
  return new Promise<void>((resolve, reject) => {
    const el = tag === 'script' ? Object.assign(document.createElement('script'), { src: at }) : Object.assign(document.createElement('link'), { rel: 'stylesheet', href: at });
    el.onload = () => resolve();
    el.onerror = () => { el.remove(); reject(new Error(at)); };
    document.head.append(el);
  });
}

function TerminalWindow() {
  const { t } = useTranslation();
  const box = useRef<HTMLDivElement>(null), [open, setOpen] = useState(false), [wrong, setWrong] = useState<string>();
  useEffect(() => {
    let gone = false, stop = () => {};
    void (async () => {
      if (!window.Terminal) { await load('link', 'hub/static/xterm.css'); await load('script', 'hub/static/xterm.js'); await load('script', 'hub/static/addon-fit.js'); }
      if (gone || !box.current) return;
      const term = new window.Terminal!({ cursorBlink: true, fontSize: 13, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace' }), fit = new window.FitAddon!.FitAddon();
      term.loadAddon(fit);
      term.open(box.current);
      const socket = new WebSocket(wsUrl('terminal')), encoder = new TextEncoder();
      socket.binaryType = 'arraybuffer';
      const size = () => { fit.fit(); if (socket.readyState === 1) socket.send(JSON.stringify({ resize: [term.rows, term.cols] })); };
      const watch = new ResizeObserver(size);
      socket.onopen = () => { setOpen(true); size(); term.focus(); };
      socket.onmessage = (e) => term.write(new Uint8Array(e.data as ArrayBuffer));
      socket.onclose = (e) => { if (!gone) { setOpen(false); setWrong(e.code === 4403 ? t('terminal.off') : t('terminal.closed')); } };
      term.onData((x) => { if (socket.readyState === 1) socket.send(encoder.encode(x)); });
      watch.observe(box.current);
      stop = () => { watch.disconnect(); socket.close(); term.dispose(); };
    })().catch((e) => setWrong(reason(e)));
    return () => { gone = true; stop(); };
  }, [t]);
  return (
    <EditorWindow title={t('service.terminal')} dirty={open} leaving={{ title: t('terminal.leave'), body: t('terminal.leaveBody'), confirmLabel: t('terminal.end'), danger: true }}>
      <Stack>
        {wrong && <Alert color="orange">{wrong}</Alert>}
        {/* The terminal needs Escape for itself. */}
        <div ref={box} className="ui-screen" onKeyDown={(e) => { if (e.key === 'Escape') e.stopPropagation(); }} />
        <Text size="sm" c="dimmed">{t('terminal.hint')}</Text>
      </Stack>
    </EditorWindow>
  );
}
registerWindow('terminal', TerminalWindow, true);
