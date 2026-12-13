# Provider templates

One file per provider type. `thoth provider add <type>` reads it to know how to
log in, which tier it sits in, which models each plan includes, and how it
plugs into CLIProxyAPI.

Keys:
- `auth`: `oauth` (CLIProxyAPI login flow), `cookie` (Gemini Web), or `api_key`.
- `cliproxy.kind`: `oauth`, `copilot`, `claude-api`, `gemini-api`, `openai-compat`, or `gemini-web`.
  `copilot` is OAuth whose models CLIProxyAPI lists as `copilot/<model>`.
- `cliproxy.device_flow`: the login shows a code to type at a URL instead of a localhost callback.
- `offers`: router alias -> upstream model, or a list in order of preference (`"*"` = first chosen model). Only models in the chosen plan are used.
- `privacy_ok`: when false, requests that look like they carry secrets skip this provider.
- `test_model`: the cheap model used by `thoth provider test` (falls back to the first chosen model).
- `model_filter`: for OAuth types, a regex picking this provider's models out of the gateway's list.

Model names change with every release, so `thoth provider add` asks the
provider which models it serves and lets you pick (the plan's models are
preselected; unattended runs take that preselection). Router aliases whose
template model is missing move to the closest chosen model. Redo it any time
with `thoth provider models <name> --choose`, or point one alias with
`thoth provider set <name> --offer thoth-research=<model>`.
