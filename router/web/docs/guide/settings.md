# Settings

## Appearance

The theme for the whole Hub, for everyone who uses it, on every device. Point at one to see it, and click to keep it. **Same as the device** is light by day and dark at night, if your device is.

## Sign-in

You sign in with the system account of the machine. You can also use an OpenID Connect provider such as Authentik, Authelia, Keycloak or Google:

1. Make a client at the provider, with the redirect address shown on the page.
2. Fill in the issuer address, the client ID and the secret.
3. Say who may sign in, by user or by group.
4. Turn on **Offer it on the sign-in page** and save.
5. Sign out and try it. After that you can turn the system password off.

> **Warning:** Everyone allowed here can control every service.

If the provider is ever down, run `thoth hub oidc --password-login on` on the machine.

## Updates

**Check for updates** only looks. **Update now** updates Thoth and its services one after the other, and the Hub goes away for a moment. A service that isn’t healthy afterwards goes back to its old version.

## Alerts

Thoth can send a message before a sign-in expires, for example to ntfy, Discord or Slack. Set it up on the machine with `thoth notify set --url <webhook>`.

## Debug report

One text with the state and the errors of every service, to paste to Claude. Keys, passwords, tokens and email addresses are removed, but look through it before you share it.

- **Copy and start anew** copies it, and the next report holds only what happens after that.
- **Download full logs** gives you a file to attach, and the report then points to it.
