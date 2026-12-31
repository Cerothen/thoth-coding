import type { Service, ServiceLink } from './types';

const host = location.hostname;
/** A path on the HTTPS front door; ":3443/" is a port of its own. */
export const doorUrl = (path: string) => `https://${host}${path}`;
/** The page a person opens on the front door, if the service has one there. The Hub's sign-in works only there. */
export const door = (s: Service) => (s.links ?? []).find((l) => l.https && !l.label.startsWith('API'));
/** A service's own port; the usual port of the scheme is left out. */
export function portUrl(s: Service, path = s.path ?? '/') {
  const scheme = s.scheme ?? 'http', usual = (scheme === 'https' && s.port === 443) || (scheme === 'http' && s.port === 80);
  return `${scheme}://${host}${usual ? '' : `:${s.port}`}${path}`;
}
export const openUrl = (s: Service) => { const d = door(s); return d?.https ? doorUrl(d.https) : s.port && s.public ? portUrl(s) : undefined; };
/** Where another address of a service leads, or undefined if only this machine reaches it. */
export const linkUrl = (s: Service, l: ServiceLink) => (l.hub ? `hub/api/${l.hub}` : l.https ? doorUrl(l.https) : s.public ? portUrl(s, l.path) : undefined);
/** thoth starts and stops only its own services. */
export const controllable = (s?: Service) => !!s?.unit?.startsWith('thoth-');
