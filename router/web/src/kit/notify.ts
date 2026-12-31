import { notifications } from '@mantine/notifications';
import { reason } from '../app/api';
import i18n from '../i18n';

/** Green: it worked. One word if possible. */
export const done = (message: string) => void notifications.show({ message, color: 'green' });
/** Red: it didn't, and why. */
export const failed = (e: unknown) => void notifications.show({ title: i18n.t('common.failed'), message: e instanceof TypeError ? i18n.t('common.offline') : reason(e), color: 'red', autoClose: 10_000 });
/** Does something and says so. Answers whether it worked. */
export async function attempt(what: () => Promise<unknown>, message?: string) {
  try { await what(); } catch (e) { failed(e); return false; }
  if (message) done(message);
  return true;
}
/** One call for each name, in turn; says which ones failed. */
export async function eachOf(names: string[], call: (name: string) => Promise<unknown>) {
  const wrong: string[] = [];
  for (const n of names) try { await call(n); } catch (e) { wrong.push(`${n}: ${reason(e)}`); }
  done(i18n.t('common.doneOf', { n: names.length - wrong.length, all: names.length }));
  if (wrong.length) failed(new Error(wrong.join('\n')));
}
/** "a, b, c and 4 more". */
export const nameList = (names: string[]) => (names.length > 6 ? i18n.t('common.andMore', { names: names.slice(0, 6).join(', '), n: names.length - 6 }) : names.join(', '));
export async function copy(text: string) {
  try { await navigator.clipboard.writeText(text); } catch {
    // Pages over plain HTTP have no clipboard API.
    const box = Object.assign(document.createElement('textarea'), { value: text });
    document.body.append(box); box.select(); document.execCommand('copy'); box.remove();
  }
  done(i18n.t('common.copied'));
}
