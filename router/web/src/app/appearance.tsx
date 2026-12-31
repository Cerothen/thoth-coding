import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { setLanguage } from '../i18n';
import { api, reload } from './api';
import { useHub } from './data';
import { themeById } from './themes';

export interface Appearance { theme: string; language: string }
/** The server writes the choice into the page, so that the first picture already has the right colours. */
const written = (): Appearance => ({ theme: document.documentElement.dataset.theme ?? '', language: document.documentElement.dataset.language ?? '' });
export const firstLanguage = () => written().language;

const Ctx = createContext<{ now: Appearance; choose: (x: Partial<Appearance>) => Promise<void>; /** Wears a theme while it is pointed at. */ tryOn: (theme: string | null) => void; tried: string | null }>(null!);
export const useAppearance = () => useContext(Ctx);

/** Theme and language. One choice for everybody, kept on the server. */
export function AppearanceProvider({ children }: { children: ReactNode }) {
  const saved = useHub().data?.me?.appearance;
  const [now, setNow] = useState(written), [tried, tryOn] = useState<string | null>(null);
  const theme = saved?.theme, language = saved?.language;
  useEffect(() => { if (theme !== undefined && language !== undefined) { setNow({ theme, language }); void setLanguage(language); } }, [theme, language]);
  const choose = useCallback(async (x: Partial<Appearance>) => {
    const next = { ...now, ...x };
    // The sign-in page only needs to know whether it is light or dark.
    await api('appearance', { ...next, scheme: next.theme && themeById(next.theme, false).scheme });
    setNow(next);
    reload('hub');
  }, [now]);
  const value = useMemo(() => ({ now, choose, tried, tryOn }), [now, choose, tried]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
