"""MCP servers of the dev user's Claude Code, for the Hub's MCP panel.

MCP servers here are stdio programs that each Claude Code session starts for
itself, so there is no service to watch: "status" is Claude Code's own health
check (`claude mcp list`), and logs are the per-session files Claude Code
writes under ~/.cache/claude-cli-nodejs/<project>/mcp-logs-<server>/.
Disabling a server moves its config aside (thoth keeps it) so it can come back.
"""

from __future__ import annotations

import json
import os
import pwd
import re
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any

from ..admin.paths import Paths, read_env_file
from .services import MASK

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
CHECK_DIR = ".thoth-mcp-check"  # a folder trusted only for the health check


class McpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def dev_user(paths: Paths) -> str:
    return read_env_file(paths.thoth_env).get("THOTH_DEV_USER", "coder")


def _home(user: str) -> Path:
    try:
        return Path(pwd.getpwnam(user).pw_dir)
    except KeyError as exc:
        raise McpError(503, f"dev user {user} does not exist; is claude-code installed?") from exc


def _claude(user: str) -> str:
    return str(_home(user) / ".local" / "bin" / "claude")


def run_claude(user: str, args: list[str], timeout: int = 180, cwd: Path | None = None,
               stdin: str | None = None) -> subprocess.CompletedProcess:
    home = _home(user)
    command = ["runuser", "-u", user, "--", "env", "-i", "LANG=C.UTF-8", f"HOME={home}", f"USER={user}",
               "PATH=" + f"{home}/.local/bin:/usr/local/bin:/usr/bin:/bin", _claude(user), *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False,
                          cwd=str(cwd or home), input=stdin)


def claude_command(user: str, args: list[str]) -> list[str]:
    """The same as run_claude, as an argv for a Hub job (live output on a PTY)."""
    home = _home(user)
    return ["runuser", "-u", user, "--", "env", "-i", "LANG=C.UTF-8", f"HOME={home}", f"USER={user}",
            "PATH=" + f"{home}/.local/bin:/usr/local/bin:/usr/bin:/bin", _claude(user), *args]


def _user_config(user: str) -> dict[str, Any]:
    try:
        return json.loads((_home(user) / ".claude.json").read_text())
    except (OSError, ValueError):
        return {}


def stash_file(paths: Paths) -> Path:
    return paths.etc / "mcp-disabled.json"


def _stash(paths: Paths) -> dict[str, Any]:
    try:
        return json.loads(stash_file(paths).read_text())
    except (OSError, ValueError):
        return {}


def _save_stash(paths: Paths, stash: dict[str, Any]) -> None:
    stash_file(paths).write_text(json.dumps(stash, indent=2))
    stash_file(paths).chmod(0o600)


def _masked(config: dict[str, Any]) -> dict[str, Any]:
    shown = dict(config)
    for key in ("env", "headers"):
        if isinstance(shown.get(key), dict):
            shown[key] = {k: MASK for k in shown[key]}
    return shown


def _trust_check_dir(user: str) -> Path:
    """Claude Code skips health checks in folders it hasn't been told to trust."""
    home = _home(user)
    check_dir = home / CHECK_DIR
    entry = pwd.getpwnam(user)
    if not check_dir.exists():
        check_dir.mkdir()
        os.chown(check_dir, entry.pw_uid, entry.pw_gid)
    config_file = home / ".claude.json"
    try:
        config = json.loads(config_file.read_text())
    except (OSError, ValueError):
        return check_dir
    project = config.setdefault("projects", {}).setdefault(str(check_dir), {})
    if not project.get("hasTrustDialogAccepted"):
        project["hasTrustDialogAccepted"] = True
        tmp = config_file.with_name(".claude.json.thoth-tmp")
        tmp.write_text(json.dumps(config, indent=2))
        os.chown(tmp, entry.pw_uid, entry.pw_gid)
        tmp.chmod(0o600)
        tmp.replace(config_file)
    return check_dir


def parse_list(output: str) -> dict[str, dict[str, str]]:
    """`name: target - ✓ Connected` lines from `claude mcp list`."""
    results = {}
    for line in output.splitlines():
        if ": " not in line or " - " not in line:
            continue
        name, rest = line.split(": ", 1)
        target, status = rest.rsplit(" - ", 1)
        state = "ok" if re.search(r"connected", status, re.I) and not re.search(r"fail|not ", status, re.I) else (
            "unchecked" if "not checked" in status.lower() or "pending" in status.lower() else "failing")
        results[name.strip()] = {"target": target.strip(), "status": status.strip(" √✓×✗⏸"), "state": state}
    return results


def servers(paths: Paths, check: bool) -> dict[str, Any]:
    user = dev_user(paths)
    configured = (_user_config(user).get("mcpServers") or {})
    health: dict[str, dict[str, str]] = {}
    error = ""
    if check and not Path(_claude(user)).exists():
        error = f"Claude Code is not installed for {user} (component claude-code); nothing to check"
    elif check:
        try:
            result = run_claude(user, ["mcp", "list"], cwd=_trust_check_dir(user))
            health = parse_list(result.stdout)
            if result.returncode != 0 and not health:
                error = (result.stderr or result.stdout).strip()[-500:]
        except (OSError, subprocess.TimeoutExpired, McpError) as exc:
            error = str(exc)
    # How each server reaches Open WebUI, from the last `thoth-admin mcp-sync`.
    try:
        openwebui = json.loads((paths.hub_dir / "mcp-openwebui.json").read_text()).get("servers") or {}
    except (OSError, ValueError):
        openwebui = {}
    rows = []
    for name, config in configured.items():
        row = {"name": name, "enabled": True, "config": _masked(config),
               "kind": config.get("type", "stdio"), "state": "unchecked", "status": "not checked yet",
               "openwebui": openwebui.get(name, "")}
        row.update({k: v for k, v in health.get(name, {}).items() if k in ("state", "status")})
        rows.append(row)
    for name, config in _stash(paths).items():
        rows.append({"name": name, "enabled": False, "config": _masked(config), "kind": config.get("type", "stdio"),
                     "state": "disabled", "status": "disabled in the Hub"})
    return {"user": user, "servers": sorted(rows, key=lambda r: r["name"]), "checked": check,
            "checked_at": time.time() if check else None, "error": error}


def disable(paths: Paths, name: str) -> None:
    user = dev_user(paths)
    config = (_user_config(user).get("mcpServers") or {}).get(name)
    if config is None:
        raise McpError(404, f"no enabled MCP server named {name}")
    stash = _stash(paths)
    stash[name] = config
    _save_stash(paths, stash)
    result = run_claude(user, ["mcp", "remove", name, "--scope", "user"], timeout=60)
    if result.returncode != 0:
        raise McpError(500, (result.stderr or result.stdout).strip() or "claude mcp remove failed")


def enable(paths: Paths, name: str) -> None:
    stash = _stash(paths)
    if name not in stash:
        raise McpError(404, f"no disabled MCP server named {name}")
    result = run_claude(dev_user(paths), ["mcp", "add-json", name, "-", "--scope", "user"], timeout=60,
                        stdin=json.dumps(stash[name]))
    if result.returncode != 0:
        raise McpError(500, (result.stderr or result.stdout).strip() or "claude mcp add-json failed")
    del stash[name]
    _save_stash(paths, stash)


def remove_disabled(paths: Paths, name: str) -> bool:
    stash = _stash(paths)
    if name in stash:
        del stash[name]
        _save_stash(paths, stash)
        return True
    return False


# ---------- presets (mcp.d/*.yaml) and custom servers ----------
#
# A preset describes one integration: what it is, its risks, the access it
# needs, the fields the person fills in, and the Claude Code config built
# from them. Placeholders: {{field}}, {{HOME}} (dev user's home), {{NAME}}
# (the server's name), {{THOTH_HOME}}, and {{basic:user_field,secret_field}}
# for an HTTP Basic credential. An args item may be {if: field, then: [...],
# else: [...]} to add flags only when a yes/no field is on (or a text field
# is filled in). Optional fields left empty drop their env/header entry,
# their URL query parameter, or their flag and value from args.

RISK_LEVELS = ("low", "moderate", "high", "critical")
_TRUE = {"1", "true", "yes", "on"}


def load_presets(paths: Paths) -> dict[str, dict[str, Any]]:
    import yaml
    presets = {}
    for file in sorted(paths.mcp_catalog_dir.glob("*.yaml")):
        spec = yaml.safe_load(file.read_text())
        presets[spec["preset"]] = spec
    return presets


def stable_thoth_home(paths: Paths) -> Path:
    """Configs outlive a release, so point them at the `current` link, not a version folder."""
    current = Path("/opt/thoth/app/current")
    return current if current.exists() else paths.home


def _is_on(value: str) -> bool:
    return str(value).strip().lower() in _TRUE


def _field_values(spec: dict[str, Any], values: dict[str, str]) -> dict[str, str]:
    """Fills defaults, normalizes yes/no fields, and checks required, choice and reject rules."""
    filled: dict[str, str] = {}
    for field in spec.get("fields", []):
        key, kind = field["key"], field.get("type", "secret" if field.get("secret") else "text")
        raw = values.get(key)
        value = str(raw).strip() if raw is not None else ""
        if not value and field.get("default") is not None:
            value = str(field["default"])
        if kind == "bool":
            value = "true" if _is_on(value) else "false"
        if kind == "choice" and value and value not in [str(o["value"]) for o in field.get("options", [])]:
            raise McpError(400, f"{field['label']}: choose one of the listed options")
        if field.get("required") and not value:
            raise McpError(400, f"{field['label']} is required")
        filled[key] = value
    for field in spec.get("fields", []):
        for rule in field.get("reject", []):
            unless = rule.get("unless")
            if filled.get(field["key"]) and re.search(rule["pattern"], filled[field["key"]]) \
                    and not (unless and _is_on(filled.get(unless, ""))):
                raise McpError(400, rule["message"])
    if spec.get("confirm") and not _is_on(values.get("confirm_risk", "")):
        raise McpError(400, "This integration needs you to confirm its risk first: " + spec["confirm"])
    return filled


def _clean_url(url: str) -> str:
    """Drops query parameters whose value was left empty."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    parts = urlsplit(url)
    if not parts.query:
        return url
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if v != ""]
    return urlunsplit(parts._replace(query=urlencode(kept, safe=",:/")))


def render_preset(spec: dict[str, Any], values: dict[str, str], home: Path, name: str = "",
                  thoth_home: Path | None = None) -> dict[str, Any]:
    """The preset's Claude Code config with every placeholder filled in."""
    import base64
    filled = _field_values(spec, values)
    names = {**filled, "HOME": str(home), "NAME": name or spec["preset"],
             "THOTH_HOME": str(thoth_home or "/opt/thoth/app/current")}

    def basic(match: re.Match) -> str:
        user, secret = filled.get(match.group(1), ""), filled.get(match.group(2), "")
        return base64.b64encode(f"{user}:{secret}".encode()).decode() if user and secret else ""

    def fill(text: str) -> str:
        text = re.sub(r"\{\{basic:(\w+),(\w+)\}\}", basic, str(text))
        for key, value in names.items():
            text = text.replace("{{" + key + "}}", value)
        return text

    def expand_args(items: list[Any]) -> list[str]:
        out: list[str] = []
        for item in items:
            if isinstance(item, dict):
                chosen = item.get("then", []) if filled.get(item["if"], "") not in ("", "false") else item.get("else", [])
                out += expand_args(chosen)
                continue
            value = fill(item)
            if not value and out and out[-1].startswith("-"):
                out.pop()  # empty optional value: drop its flag too
                continue
            if value or not str(item):
                out.append(value)
        return out

    config = json.loads(json.dumps(spec["config"]))
    for section in ("env", "headers"):
        if isinstance(config.get(section), dict):
            entries = {k: fill(v).strip() for k, v in config[section].items()}
            config[section] = {k: v for k, v in entries.items() if v and v not in ("Bearer", "Basic")}
            if not config[section]:
                del config[section]
    if "url" in config:
        config["url"] = _clean_url(fill(config["url"]))
    if "command" in config:
        config["command"] = fill(config["command"])
    if "args" in config:
        config["args"] = expand_args(config["args"])
    if isinstance(config.get("oauth"), dict):
        oauth = {k: fill(v) for k, v in config["oauth"].items()}
        oauth = {k: v for k, v in oauth.items() if v}
        if "callbackPort" in oauth:
            oauth["callbackPort"] = int(oauth["callbackPort"])
        if oauth:
            config["oauth"] = oauth
        else:
            del config["oauth"]
    return config


def render_files(spec: dict[str, Any], values: dict[str, str], home: Path, name: str) -> list[tuple[str, str]]:
    """Extra private files a preset writes (a kubeconfig-style TOML, ...): (path, content)."""
    filled = _field_values(spec, values)
    names = {**filled, "HOME": str(home), "NAME": name}
    files = []
    for folder in spec.get("dirs", []):  # folders the server expects to exist
        for key, value in names.items():
            folder = folder.replace("{{" + key + "}}", value)
        files.append((folder.rstrip("/") + "/", ""))
    for entry in spec.get("files", []):
        path, content = entry["path"], entry["content"]
        for key, value in names.items():
            path = path.replace("{{" + key + "}}", value)
            content = content.replace("{{" + key + "}}", value)
        files.append((path, content))
    return files


def _user_env(user: str) -> list[str]:
    home = _home(user)
    return ["runuser", "-u", user, "--", "env", "-i", "LANG=C.UTF-8", f"HOME={home}", f"USER={user}",
            "PATH=" + f"{home}/go/bin:{home}/.local/bin:/usr/local/bin:/usr/bin:/bin"]


def _private_file(user: str, content: str, suffix: str = ".json") -> Path:
    import secrets as pysecrets
    home = _home(user)
    entry = pwd.getpwnam(user)
    pending = home / ".cache" / f"thoth-mcp-{pysecrets.token_hex(6)}{suffix}"
    pending.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(content)
    os.chown(pending, entry.pw_uid, entry.pw_gid)
    return pending


# Tools of a browser that accepts untrusted certificates that run page JavaScript
# (which can go anywhere): Claude Code asks before each call. Navigations go
# through the untrusted-browser-guard hook instead, which allows IP addresses
# (same list as components/claude-code.sh).
UNTRUSTED_ASK_TOOLS = ("browser_evaluate", "browser_run_code")
IGNORE_CERTS_FLAG = "--ignore-https-errors"


def accepts_untrusted_certs(config: dict[str, Any]) -> bool:
    return IGNORE_CERTS_FLAG in [str(a) for a in config.get("args") or []]


def untrusted_ask_rules(name: str) -> list[str]:
    return [f"mcp__{name}__{tool}" for tool in UNTRUSTED_ASK_TOOLS]


def _ask_rules_step(name: str) -> str:
    """Shell step (run as the dev user) that adds the ask rules to ~/.claude/settings.json."""
    rules = shlex.quote(json.dumps(untrusted_ask_rules(name)))
    return ('s="$HOME/.claude/settings.json"; mkdir -p "$HOME/.claude"; [ -f "$s" ] || echo "{}" > "$s"; '
            f'jq --argjson r {rules} \'.permissions.ask = (((.permissions.ask // []) + $r) | unique)\' "$s" > "$s.tmp" '
            '&& chmod 600 "$s.tmp" && mv -f "$s.tmp" "$s"; '
            f'echo "{name} accepts untrusted certificates: Claude Code asks before it opens a site by hostname."')


def add_job(paths: Paths, name: str, config: dict[str, Any], install: str = "",
            files: list[tuple[str, str]] | None = None, client_secret: str = "", replace: bool = False) -> list[str]:
    """argv for a Hub job (or the CLI) that installs what the server needs and
    registers it. The config, tokens and files go through private files read
    by the job, never on a command line, and are removed after."""
    if not NAME_RE.match(name):
        raise McpError(400, "name: letters, digits, dash and underscore (Claude Code's rule)")
    user = dev_user(paths)
    home = _home(user)
    pending = _private_file(user, json.dumps(config))
    cleanup = [str(pending)]
    steps = []
    for path, content in files or []:
        if not path.startswith(str(home) + "/") or "/../" in path:
            raise McpError(400, f"preset files must live in the dev user's home, not {path}")
        if path.endswith("/"):
            steps.append(f"mkdir -p {shlex.quote(path)}")
            continue
        source = _private_file(user, content, ".tmp")
        cleanup.append(str(source))
        steps.append(f"install -D -m 600 {shlex.quote(str(source))} {shlex.quote(path)}")
    secret_file = ""
    if client_secret:
        secret_file = str(_private_file(user, client_secret, ".secret"))
        cleanup.append(secret_file)
    steps.insert(0, "trap 'rm -f " + " ".join(shlex.quote(c) for c in cleanup) + "' EXIT")
    if install:
        steps.append(f"echo {shlex.quote('Installing: ' + install)}")
        steps.append(f'("$HOME/.local/bin/mise" exec go -- {install} || {install})')
    if replace:
        steps.append(f"claude mcp remove {name} --scope user >/dev/null 2>&1 || true")
    add = f"claude mcp add-json {name} - --scope user < {shlex.quote(str(pending))}"
    if secret_file:
        add = f'MCP_CLIENT_SECRET="$(cat {shlex.quote(secret_file)})" claude mcp add-json {name} - --scope user --client-secret < {shlex.quote(str(pending))}'
    steps.append(add)
    if accepts_untrusted_certs(config):
        steps.append(_ask_rules_step(name))
    if config.get("type") in ("http", "sse") and "Authorization" not in (config.get("headers") or {}):
        steps.append(f'echo "Added {name}. It signs in with OAuth: use Sign in on the Hub\'s MCP tab, or run: thoth mcp login {name}"')
    else:
        steps.append(f'echo "Added {name}. New Claude Code sessions will load it."')
    return [*_user_env(user), "bash", "-c", "set -e; " + "; ".join(steps)]


def preset_job(paths: Paths, preset: str, name: str, values: dict[str, str]) -> list[str]:
    spec = load_presets(paths).get(preset)
    if not spec:
        raise McpError(400, f"unknown preset {preset}")
    if not NAME_RE.match(name):
        raise McpError(400, "name: letters, digits, dash and underscore (Claude Code's rule)")
    home = _home(dev_user(paths))
    config = render_preset(spec, values, home, name, stable_thoth_home(paths))
    files = render_files(spec, values, home, name)
    secret_field = spec.get("oauth_client_secret_field", "")
    client_secret = str(values.get(secret_field, "")).strip() if secret_field else ""
    return add_job(paths, name, config, spec.get("install", ""), files, client_secret)


def _key_values(text: str, separator: str, what: str) -> dict[str, str]:
    pairs = {}
    for line in str(text or "").splitlines():
        if not line.strip():
            continue
        if separator not in line:
            raise McpError(400, f"{what} lines must look like KEY{separator}value")
        key, value = line.split(separator, 1)
        if not key.strip():
            raise McpError(400, f"{what} lines need a name before '{separator.strip()}'")
        pairs[key.strip()] = value.strip()
    return pairs


def custom_config(body: dict[str, Any]) -> dict[str, Any]:
    """A server that is not in the catalog: a command, an npx/uvx package, or a remote URL."""
    from urllib.parse import urlsplit
    kind = str(body.get("kind") or ("http" if body.get("url") else "stdio"))
    env = _key_values(body.get("env", ""), "=", "Environment")
    extra_args = shlex.split(str(body.get("args", "")))
    if kind in ("http", "sse"):
        url = str(body.get("url", "")).strip()
        if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).netloc:
            raise McpError(400, "URL must start with http:// or https://")
        config: dict[str, Any] = {"type": kind, "url": url}
        headers = _key_values(body.get("headers", ""), ":", "Header")
        if headers:
            config["headers"] = headers
        oauth = {}
        if str(body.get("client_id", "")).strip():
            oauth["clientId"] = str(body["client_id"]).strip()
        if str(body.get("callback_port", "")).strip():
            port = str(body["callback_port"]).strip()
            if not port.isdigit() or not 1024 <= int(port) <= 65535:
                raise McpError(400, "callback port: a number from 1024 to 65535")
            oauth["callbackPort"] = int(port)
        if oauth:
            config["oauth"] = oauth
        return config
    if kind in ("npx", "uvx"):
        package = str(body.get("package", "")).strip()
        if not re.match(r"^[A-Za-z0-9@][A-Za-z0-9@/._+:=<>~^-]*$", package):
            raise McpError(400, "package: an npm or PyPI package name, optionally with @version")
        command, args = ("npx", ["-y", package]) if kind == "npx" else ("uvx", [package])
        config = {"type": "stdio", "command": command, "args": args + extra_args}
    elif kind == "stdio":
        command_line = shlex.split(str(body.get("command", "")))
        if not command_line:
            raise McpError(400, "give the command that starts the server")
        config = {"type": "stdio", "command": command_line[0], "args": command_line[1:] + extra_args}
    else:
        raise McpError(400, "kind: stdio, npx, uvx, http or sse")
    if env:
        config["env"] = env
    return config


def custom_job(paths: Paths, body: dict[str, Any]) -> list[str]:
    name = str(body.get("name", "")).strip()
    if not NAME_RE.match(name):
        raise McpError(400, "name: letters, digits, dash and underscore (Claude Code's rule)")
    return add_job(paths, name, custom_config(body), client_secret=str(body.get("client_secret", "")).strip())


def login_job(paths: Paths, name: str) -> list[str]:
    """OAuth sign-in for a remote server. Claude Code prints a link; when the
    browser ends on a localhost page that does not load, the address is pasted
    back into the same prompt (the Hub job terminal takes input)."""
    if not NAME_RE.match(name):
        raise McpError(400, "bad MCP server name")
    return claude_command(dev_user(paths), ["mcp", "login", name])


def current_config(paths: Paths, name: str) -> tuple[dict[str, Any], bool]:
    user = dev_user(paths)
    enabled = (_user_config(user).get("mcpServers") or {})
    if name in enabled:
        return enabled[name], True
    stash = _stash(paths)
    if name in stash:
        return stash[name], False
    raise McpError(404, f"no MCP server named {name}")


def update_config(paths: Paths, name: str, changes: dict[str, Any]) -> None:
    """Applies edits from the Hub. Secret values come back masked: a masked or
    empty value keeps what was there; null deletes the entry."""
    config, enabled = current_config(paths, name)
    config = json.loads(json.dumps(config))
    for section in ("env", "headers"):
        if section not in changes:
            continue
        merged = dict(config.get(section) or {})
        for key, value in (changes[section] or {}).items():
            if value is None:
                merged.pop(key, None)
            elif value not in ("", MASK):
                merged[str(key)] = str(value)
        config[section] = merged
    if "args" in changes and isinstance(changes["args"], list):
        config["args"] = [str(a) for a in changes["args"]]
    if "url" in changes and changes["url"]:
        config["url"] = str(changes["url"])
    if "command" in changes and changes["command"]:
        config["command"] = str(changes["command"])
    if not enabled:
        stash = _stash(paths)
        stash[name] = config
        _save_stash(paths, stash)
        return
    user = dev_user(paths)
    result = run_claude(user, ["mcp", "remove", name, "--scope", "user"], timeout=60)
    if result.returncode != 0:
        raise McpError(500, (result.stderr or result.stdout).strip() or "claude mcp remove failed")
    result = run_claude(user, ["mcp", "add-json", name, "-", "--scope", "user"], timeout=60, stdin=json.dumps(config))
    if result.returncode != 0:
        raise McpError(500, (result.stderr or result.stdout).strip() or "claude mcp add-json failed")


# ---------- logs ----------

def log_files(paths: Paths, name: str) -> list[Path]:
    """Every session's log for this server, newest first."""
    if not NAME_RE.match(name):
        raise McpError(400, "bad MCP server name")
    cache = _home(dev_user(paths)) / ".cache" / "claude-cli-nodejs"
    files = list(cache.glob(f"*/mcp-logs-{name}/*"))
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def format_line(raw: str) -> str:
    try:
        entry = json.loads(raw)
    except ValueError:
        return raw.rstrip()
    level = "error" if "error" in entry else "debug" if "debug" in entry else "info"
    message = entry.get("error") or entry.get("debug") or entry.get("info") or raw
    project = entry.get("cwd", "")
    return f"{entry.get('timestamp', '')} [{level}] {message}" + (f"  ({project})" if project else "")


def recent_lines(paths: Paths, name: str, limit: int = 200) -> list[str]:
    lines: list[str] = []
    for file in log_files(paths, name)[:5]:
        chunk = [format_line(l) for l in file.read_text(errors="replace").splitlines() if l.strip()]
        lines = chunk + lines
        if len(lines) >= limit:
            break
    return lines[-limit:]


def log_sizes(paths: Paths, name: str) -> dict[Path, int]:
    return {f: f.stat().st_size for f in log_files(paths, name)}


def new_lines(paths: Paths, name: str, sizes: dict[Path, int]) -> list[str]:
    """Lines written since `sizes` was taken, by any session; updates `sizes`."""
    lines = []
    for file in log_files(paths, name)[:10]:
        size = file.stat().st_size
        start = sizes.get(file, 0)
        if size > start:
            with file.open(errors="replace") as handle:
                handle.seek(start)
                lines += [format_line(l) for l in handle.read().splitlines() if l.strip()]
        sizes[file] = size
    return lines
