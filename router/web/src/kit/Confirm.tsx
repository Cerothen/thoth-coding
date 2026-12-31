// src/kit/Confirm.tsx
import { Button, Code, Group, List, Modal, Stack, Text, TextInput } from '@mantine/core';
import { createContext, useCallback, useContext, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

export interface ConfirmOptions {
  title: string;
  body?: ReactNode;
  /** What the action also touches. */
  list?: string[];
  listTitle?: string;
  confirmLabel?: string;
  danger?: boolean;
  /** Must be typed to confirm; for what can't be undone. */
  typed?: string;
}
const Ctx = createContext<(o: ConfirmOptions) => Promise<boolean>>(() => Promise.resolve(false));
/** const ok = await confirm({ title: t('kind.alias.delete', { count: 2 }), confirmLabel: t('common.delete'), danger: true }) */
export const useConfirm = () => useContext(Ctx);

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const [state, setState] = useState<{ o: ConfirmOptions; done: (v: boolean) => void } | null>(null);
  const [typed, setTyped] = useState('');
  const ask = useCallback((o: ConfirmOptions) => new Promise<boolean>((done) => { setTyped(''); setState({ o, done }); }), []);
  const close = (v: boolean) => { state?.done(v); setState(null); };
  const o = state?.o;
  return (
    <Ctx.Provider value={ask}>
      {children}
      <Modal opened={!!state} onClose={() => close(false)} title={o?.title} centered zIndex={1000}>
        <Stack>
          {o?.body && <Text size="sm" component="div">{o.body}</Text>}
          {!!o?.list?.length && <div><Text size="sm" fw={600} mb={4}>{o.listTitle ?? t('confirm.alsoAffects')}</Text><List size="sm" spacing={2}>{o.list.map((x) => <List.Item key={x}>{x}</List.Item>)}</List></div>}
          {o?.typed && <TextInput label={<>{t('confirm.typeToConfirm')} <Code>{o.typed}</Code></>} value={typed} onChange={(e) => setTyped(e.currentTarget.value)} data-autofocus />}
          <Group justify="flex-end">
            <Button variant="default" onClick={() => close(false)}>{t('common.cancel')}</Button>
            <Button color={o?.danger ? 'red' : undefined} disabled={!!o?.typed && typed !== o.typed} onClick={() => close(true)}>{o?.confirmLabel ?? t('common.confirm')}</Button>
          </Group>
        </Stack>
      </Modal>
    </Ctx.Provider>
  );
}
