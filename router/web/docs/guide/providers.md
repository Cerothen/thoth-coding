# Providers

A provider is an account with a company or a machine that runs models: a subscription, a prepaid balance or an API key.

## Add a provider

1. Press **New provider** and choose the type.
2. Give it a name if you have two of the same type.
3. Choose the tier, then press **Add and sign in**.
4. The next window asks for the key, or shows a link to sign in.

If the browser ends on a *localhost* page that doesn’t load, copy that page’s whole address and paste it into the window.

## Change a provider

| Setting | What it does |
| --- | --- |
| **Enabled** | A disabled provider keeps its sign-in but gets no requests |
| **Tier** | 1 is tried first, then 2, then 3 |
| **Weight** | Within a tier, the higher weight is tried first |
| **May see private code** | Turn it off if the provider may train on what you send. Aliases for private code then skip it |
| **Prices** | Used only to estimate the cost |
| **Prepaid balance** | What you loaded. It is counted down from the moment you save a new amount |

Tick several providers and press **Edit** to change them together.

## Models

**Models** in the menu of a row shows what the provider offers. Tick the ones that Thoth may use. **Refresh models** asks all providers again and updates the aliases.

## Problems with the sign-in

Thoth checks every sign-in once a day. **Test** checks it now, and **Sign in again** renews it. For Gemini in the browser there are two more:

- **Sign in with a browser** opens a browser on the server. Sign in there, wait for your chats, then press **I’m signed in**.
- **Refresh cookies** takes new ones from the same browser profile.

## Try it

**Chat** talks with one provider only, without the others as a way out. Nothing is saved.
