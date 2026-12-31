// src/kit/format.ts
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

/** The only place where dates and numbers become text: in the person's language and time zone. */
export function download(name: string, text: string, type = 'text/plain') {
  const url = URL.createObjectURL(new Blob([text], { type }));
  Object.assign(document.createElement('a'), { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
export function useFormat(timeZone?: string) {
  const lang = useTranslation().i18n.language;
  return useMemo(() => {
    const date = new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeZone }), dateTime = new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeStyle: 'short', timeZone });
    const number = new Intl.NumberFormat(lang), short = new Intl.NumberFormat(lang, { notation: 'compact', maximumFractionDigits: 1 }), money = new Intl.NumberFormat(lang, { style: 'currency', currency: 'USD' }), relative = new Intl.RelativeTimeFormat(lang, { numeric: 'auto' });
    return {
      date: (v: Date | string | number) => date.format(new Date(v)),
      dateTime: (v: Date | string | number) => dateTime.format(new Date(v)),
      number: (n: number) => number.format(n),
      /** 12K. */
      short: (n?: number | null) => (n == null ? '–' : short.format(n)),
      money: (n: number) => money.format(n),
      seconds: (n: number) => `${new Intl.NumberFormat(lang, { maximumFractionDigits: n < 10 ? 1 : 0 }).format(Math.max(0, n))} s`,
      bytes: (n?: number | null) => (n == null ? '–' : `${new Intl.NumberFormat(lang, { maximumFractionDigits: 1 }).format(n / 1024)} KB`),
      /** "3 minutes ago", "in 2 days". */
      relative: (v: Date | string | number) => {
        const s = Math.round((new Date(v).getTime() - Date.now()) / 1000);
        for (const [unit, n] of [['day', 86400], ['hour', 3600], ['minute', 60]] as const) if (Math.abs(s) >= n) return relative.format(Math.round(s / n), unit);
        return relative.format(s, 'second');
      },
    };
  }, [lang, timeZone]);
}
