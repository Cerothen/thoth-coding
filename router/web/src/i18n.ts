import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import en from './locales/en.json';

/** Another language: add its file here with a loader, and its name; the choice then shows up in Settings. */
export const LANGUAGES: { id: string; name: string }[] = [{ id: 'en', name: 'English' }];
const loaders: Record<string, () => Promise<{ default: object }>> = {};
/** Marks a text as a key without translating it, for lists that are made before the language is known. */
export const tk = <K extends string>(key: K): K => key;

void i18n.use(initReactI18next).init({ resources: { en: { translation: en } }, lng: 'en', fallbackLng: 'en', interpolation: { escapeValue: false }, returnNull: false });

/** Switches at once, without loading the page again. '' is the browser's language. */
export async function setLanguage(wanted: string) {
  const known = [wanted, ...navigator.languages].map((l) => l.slice(0, 2)).find((l) => l === 'en' || l in loaders) ?? 'en';
  if (known !== 'en' && !i18n.hasResourceBundle(known, 'translation')) i18n.addResourceBundle(known, 'translation', (await loaders[known]()).default);
  await i18n.changeLanguage(known);
  document.documentElement.lang = known;
}
export default i18n;
