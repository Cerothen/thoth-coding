import { Alert, Button, Card, Checkbox, Fieldset, Group, PasswordInput, SimpleGrid, Stack, Switch, Text, TextInput } from '@mantine/core';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api, reload } from '../app/api';
import { useApi } from '../app/data';
import { attempt, copy } from '../kit/notify';
import { Option } from '../kit/Option';
import { Lead, Line, Rich } from '../kit/parts';
import { Wait } from '../kit/Wait';

const TEXTS = ['public_url', 'issuer', 'client_id', 'name', 'scopes', 'user_claim', 'groups_claim', 'ca_file', 'openwebui_url'] as const;
type Texts = Record<(typeof TEXTS)[number], string>;
interface Oidc extends Texts { enabled: boolean; password_login: boolean; openwebui: boolean; allowed_users: string[]; allowed_groups: string[]; has_secret: boolean; openwebui_installed: boolean; openwebui_accounts: string[]; signed_in_with: string }
interface Draft extends Texts { enabled: boolean; password_login: boolean; openwebui: boolean; allowed_users: string; allowed_groups: string; client_secret: string }

export function SignIn() {
  const q = useApi<Oidc>('oidc', 'oidc');
  // A new answer after Save starts the form anew.
  return q.data ? <Form key={q.dataUpdatedAt} s={q.data} /> : <Wait error={q.error} />;
}

function Form({ s }: { s: Oidc }) {
  const { t } = useTranslation();
  const [first] = useState<Draft>(() => ({
    ...Object.fromEntries(TEXTS.map((k) => [k, s[k] ?? ''])) as Texts, public_url: s.public_url || location.origin + location.pathname,
    enabled: s.enabled, password_login: s.password_login, openwebui: s.openwebui, allowed_users: s.allowed_users.join(', '), allowed_groups: s.allowed_groups.join(', '), client_secret: '',
  }));
  const [d, setD] = useState(first), [saving, setSaving] = useState(false);
  const set = (x: Partial<Draft>) => setD((o) => ({ ...o, ...x }));
  const text = (k: keyof Texts | 'allowed_users' | 'allowed_groups') => ({ value: d[k], onChange: (e: { currentTarget: { value: string } }) => set({ [k]: e.currentTarget.value }) });
  // The same rules as oidc_redirect_uri and openwebui_url in hubconfig.py.
  const hub = d.public_url.trim().replace(/\/+$/, ''), webui = d.openwebui_url.trim().replace(/\/+$/, '') || (/^https?:\/\/[^/]+\/hub$/.test(hub) ? hub.slice(0, -4) : '');
  const uris = [{ name: t('signIn.hub'), uri: `${hub}/oidc/callback` }, ...(s.openwebui_installed && d.openwebui ? [{ name: t('signIn.webui'), uri: webui && `${webui}/oauth/oidc/login/callback` }] : [])];
  // Until somebody came in through the provider, the password stays: a wrong setting would lock everybody out.
  const locked = s.password_login && s.signed_in_with !== 'oidc';
  const missing = d.enabled && !(d.issuer.trim() && d.client_id.trim());
  const save = async () => {
    setSaving(true);
    const list = (x: string) => x.split(',').map((v) => v.trim()).filter(Boolean);
    if (await attempt(() => api('oidc', { ...d, allowed_users: list(d.allowed_users), allowed_groups: list(d.allowed_groups) }), t('common.saved'))) reload('oidc');
    setSaving(false);
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); void save(); }}><Stack maw={860}>
      <Lead text={t('signIn.lead')} />
      <Option id="oidc"><Switch label={t('signIn.offer')} checked={d.enabled} onChange={(e) => set({ enabled: e.currentTarget.checked })} /></Option>
      <Fieldset legend={t('signIn.provider')}><Stack>
        <Option id="issuer"><TextInput label={t('f.issuer')} description={t('signIn.issuerHint')} placeholder={'https://auth.example.com'} {...text('issuer')} /></Option>
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <TextInput label={t('signIn.clientId')} {...text('client_id')} />
          <PasswordInput label={t('signIn.clientSecret')} autoComplete="off" placeholder={s.has_secret ? t('signIn.unchanged') : t('signIn.noSecret')} value={d.client_secret} onChange={(e) => set({ client_secret: e.currentTarget.value })} />
        </SimpleGrid>
        <TextInput label={t('signIn.publicUrl')} {...text('public_url')} />
        <div><Text size="sm" mb="xs">{t('signIn.register', { count: uris.length })}</Text>{uris.map((u) => <Line key={u.name} label={u.name}>{u.uri ? <Group gap="xs" justify="flex-end"><Rich text={`\`${u.uri}\``} /><Button size="compact-xs" variant="light" onClick={() => void copy(u.uri)}>{t('common.copy')}</Button></Group> : t('signIn.webuiMissing')}</Line>)}</div>
      </Stack></Fieldset>
      <Fieldset legend={t('signIn.who')}><Stack>
        <Alert color="orange" variant="light">{t('signIn.power')}</Alert>
        <Option id="allowed"><SimpleGrid cols={{ base: 1, sm: 2 }}>
          <TextInput label={t('f.allowedUsers')} description={t('signIn.usersHint')} {...text('allowed_users')} />
          <TextInput label={t('signIn.groups')} description={t('signIn.groupsHint')} {...text('allowed_groups')} />
        </SimpleGrid></Option>
        <Option id="password"><Checkbox label={t('f.passwordLogin')} description={locked ? t('signIn.passwordLocked') : <Rich text={t('signIn.passwordHint')} />} disabled={locked} checked={d.password_login} onChange={(e) => set({ password_login: e.currentTarget.checked })} /></Option>
      </Stack></Fieldset>
      <Option id="openwebui"><Fieldset legend={t('signIn.webui')}>{!s.openwebui_installed ? <Text size="sm" c="dimmed">{t('signIn.webuiNotInstalled')}</Text> : <Stack>
        <Checkbox label={t('f.openwebui')} description={`${t('signIn.webuiHint')} ${s.openwebui_accounts.length ? t('signIn.accounts', { names: s.openwebui_accounts.join(', ') }) : t('signIn.noAccounts')}`} checked={d.openwebui} onChange={(e) => set({ openwebui: e.currentTarget.checked })} />
        <TextInput label={t('signIn.webuiUrl')} description={t('signIn.webuiUrlHint')} {...text('openwebui_url')} />
      </Stack>}</Fieldset></Option>
      <Card withBorder><Text fw={600} size="sm" mb="xs">{t('signIn.more')}</Text><SimpleGrid cols={{ base: 1, sm: 2 }}>
        <TextInput label={t('signIn.button')} {...text('name')} /><TextInput label={t('signIn.scopes')} {...text('scopes')} />
        <TextInput label={t('signIn.userClaim')} {...text('user_claim')} /><TextInput label={t('signIn.groupsClaim')} {...text('groups_claim')} />
        <TextInput label={t('signIn.caFile')} {...text('ca_file')} />
      </SimpleGrid></Card>
      <Group><Button type="submit" loading={saving} disabled={missing || JSON.stringify(d) === JSON.stringify(first)}>{t('common.save')}</Button>{missing && <Text size="sm" c="dimmed">{t('signIn.missing')}</Text>}</Group>
    </Stack></form>
  );
}
