# Provider templates

One file per provider type. `thoth provider add <type>` reads it to know how to
log in, which tier it sits in, which models each plan includes, and how it
plugs into CLIProxyAPI.

Keys:
- `auth`: `oauth` (CLIProxyAPI login flow), `cookie` (Gemini Web), or `api_key`.
- `cliproxy.kind`: `oauth`, `claude-api`, `gemini-api`, `openai-compat`, or `gemini-web`.
- `offers`: router alias -> upstream model. Only models in the chosen plan are used.
- `privacy_ok`: when false, requests that look like they carry secrets skip this provider.
- `test_model`: the cheap model used by `thoth provider test`.

Model names change with every release. If a provider rejects a name, check what
it serves with `thoth provider models <name>` and fix it with
`thoth provider set <name> --models a,b,c`.
