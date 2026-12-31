import { Alert, Button, Group, Paper, Select, Stack, Text, Textarea, Typography } from '@mantine/core';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { ApiError, at, reason } from '../../app/api';
import { useApi } from '../../app/data';
import { EditorWindow, registerWindow, type EditorProps } from '../../kit/EditorStack';
import { Lead } from '../../kit/parts';

interface Message { role: 'user' | 'assistant'; content: string }
interface Piece { error?: { message?: string }; choices?: { delta?: { content?: string; reasoning_content?: string } }[] }

/** Sends the talk so far and calls `more` with the answer as it grows. */
async function ask(path: string, body: object, signal: AbortSignal, more: (answer: string, thinking: string) => void, nothing: string) {
  const r = await fetch(`hub/api/${path}`, { method: 'POST', signal, headers: { 'x-thoth-hub': '1', 'content-type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok || !r.body) throw new ApiError(((await r.json().catch(() => ({}))) as { detail?: string }).detail ?? `HTTP ${r.status}`, r.status);
  // Lines of "data: {…}", the last one "data: [DONE]".
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = '', answer = '', thinking = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    const lines = (rest + value).split(/\r?\n/);
    rest = lines.pop()!;
    for (const line of lines) {
      const text = line.startsWith('data:') ? line.slice(5).trim() : '';
      if (!text || text === '[DONE]') continue;
      let piece: Piece;
      try { piece = JSON.parse(text) as Piece; } catch { continue; }
      if (piece.error) throw new Error(piece.error.message ?? JSON.stringify(piece.error));
      const delta = piece.choices?.[0]?.delta;
      answer += delta?.content ?? '';
      thinking += delta?.reasoning_content ?? '';
      more(answer, thinking);
    }
  }
  // Some models send everything as thoughts.
  if (!answer && !thinking) throw new Error(nothing);
  return answer || thinking;
}

const Words = ({ text }: { text: string }) => <Typography fz="sm"><Markdown skipHtml remarkPlugins={[remarkGfm]} components={{ a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> }}>{text}</Markdown></Typography>;

/** A talk with the models of a provider (`provider:<name>`) or a sub-agent (`agent:<name>`). It is kept nowhere. */
function ChatWindow({ id }: EditorProps) {
  const { t } = useTranslation();
  const cut = id!.indexOf(':'), agent = id!.slice(0, cut) === 'agent', name = id!.slice(cut + 1);
  const models = useApi<{ models: string[] }>('chat-models', `chat/models?provider=${at(name)}`, { enabled: !agent });
  const [picked, setPicked] = useState<string | null>(null), model = picked ?? models.data?.models[0] ?? null;
  const [talk, setTalk] = useState<Message[]>([]), [d, setD] = useState(''), [now, setNow] = useState<{ answer: string; thinking: string } | null>(null), [wrong, setWrong] = useState<string>();
  const running = useRef<AbortController>(null), end = useRef<HTMLDivElement>(null), field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => () => running.current?.abort(), []);
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }); }, [talk, now, wrong]);
  const send = async () => {
    const text = d.trim();
    if (!text || now || (!agent && !model)) return;
    const all: Message[] = [...talk, { role: 'user', content: text }], stop = new AbortController();
    running.current = stop;
    setD(''); setWrong(undefined); setTalk(all); setNow({ answer: '', thinking: '' });
    try {
      const answer = await ask(agent ? `agents/${at(name)}/chat/stream` : 'chat/stream', agent ? { messages: all } : { provider: name, model, messages: all }, stop.signal, (answer, thinking) => { if (!stop.signal.aborted) setNow({ answer, thinking }); }, t('chat.empty'));
      if (!stop.signal.aborted) setTalk([...all, { role: 'assistant', content: answer }]);
    } catch (e) {
      // The talk keeps only questions that got an answer; this one goes back into the field.
      if (!stop.signal.aborted) { setTalk(talk); setD(text); setWrong(reason(e)); }
    }
    if (running.current === stop) { setNow(null); field.current?.focus(); }
  };
  const fresh = () => { running.current?.abort(); running.current = null; setTalk([]); setNow(null); setWrong(undefined); };
  return (
    <EditorWindow title={t('chat.title', { name })} footer={<Button variant="light" disabled={!talk.length} onClick={fresh}>{t('chat.fresh')}</Button>}>
      <Stack>
        <Lead text={agent ? t('chat.agentLead') : t('chat.providerLead', { name })} />
        {!agent && <Select label={t('f.model')} searchable allowDeselect={false} maw={420} data={models.data?.models ?? []} value={model} onChange={setPicked} error={models.error ? reason(models.error) : undefined} />}
        <Stack gap="sm" aria-live="polite">
          {talk.map((m, i) => <Paper key={i} withBorder p="sm" maw="85%" style={{ alignSelf: m.role === 'user' ? 'flex-end' : 'flex-start' }} bg={m.role === 'user' ? 'var(--mantine-primary-color-light)' : undefined}>{m.role === 'user' ? <Text size="sm" style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{m.content}</Text> : <Words text={m.content} />}</Paper>)}
          {now && <Paper withBorder p="sm" maw="85%" style={{ alignSelf: 'flex-start' }}>{now.answer ? <Words text={now.answer} /> : <Text size="sm" c="dimmed" fs="italic" style={{ whiteSpace: 'pre-wrap' }}>{now.thinking || t('chat.waiting')}</Text>}</Paper>}
          {wrong && <Alert color="red" title={t('common.failed')}>{wrong}</Alert>}
        </Stack>
        <div ref={end}><Group gap="xs" align="flex-end" wrap="nowrap">
          <Textarea ref={field} style={{ flex: 1 }} autosize minRows={2} maxRows={8} data-autofocus aria-label={t('chat.message')} placeholder={t('chat.message')} value={d} onChange={(e) => setD(e.currentTarget.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }} />
          <Button loading={!!now} disabled={!d.trim() || (!agent && !model)} onClick={() => void send()}>{t('job.send')}</Button>
        </Group></div>
      </Stack>
    </EditorWindow>
  );
}
registerWindow('chat', ChatWindow, true);
