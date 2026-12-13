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
import subprocess
import time
from pathlib import Path
from typing import Any

from ..admin.paths import Paths, read_env_file
from .services import MASK

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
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
    rows = []
    for name, config in configured.items():
        row = {"name": name, "enabled": True, "config": _masked(config),
               "kind": config.get("type", "stdio"), "state": "unchecked", "status": "not checked yet"}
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


# ---------- presets (mcp.d/*.yaml): GitHub, Gitea, Forgejo, ... ----------

def load_presets(paths: Paths) -> dict[str, dict[str, Any]]:
    import yaml
    presets = {}
    for file in sorted(paths.mcp_catalog_dir.glob("*.yaml")):
        spec = yaml.safe_load(file.read_text())
        presets[spec["preset"]] = spec
    return presets


def render_preset(spec: dict[str, Any], values: dict[str, str], home: Path) -> dict[str, Any]:
    """The preset's config with {{field}} filled in. Optional fields left empty
    drop their env/header entry, or their flag and value from args."""
    for field in spec.get("fields", []):
        if field.get("required") and not str(values.get(field["key"], "")).strip():
            raise McpError(400, f"{field['label']} is required")
    filled = {f["key"]: str(values.get(f["key"], "")).strip() for f in spec.get("fields", [])}
    filled["HOME"] = str(home)

    def fill(text: str) -> str:
        for key, value in filled.items():
            text = text.replace("{{" + key + "}}", value)
        return text

    config = json.loads(json.dumps(spec["config"]))
    for section in ("env", "headers"):
        if isinstance(config.get(section), dict):
            config[section] = {k: fill(v) for k, v in config[section].items()
                               if fill(v).strip() and not fill(v).strip().endswith(("Bearer", "Bearer "))}
    if "url" in config:
        config["url"] = fill(config["url"])
    if "command" in config:
        config["command"] = fill(config["command"])
    args = []
    for arg in config.get("args", []):
        value = fill(arg)
        if not value and args and args[-1].startswith("-"):
            args.pop()  # empty optional value: drop its flag too
            continue
        args.append(value)
    if "args" in config:
        config["args"] = args
    return config


def preset_job(paths: Paths, preset: str, name: str, values: dict[str, str]) -> list[str]:
    """argv for a Hub job: install the server's binary if the preset needs one,
    then register it. The config (with its token) goes through a private file
    read on stdin, never on a command line, and the file is removed after."""
    import secrets as pysecrets
    spec = load_presets(paths).get(preset)
    if not spec:
        raise McpError(400, f"unknown preset {preset}")
    if not NAME_RE.match(name):
        raise McpError(400, "name: letters, digits, dot, dash, underscore")
    user = dev_user(paths)
    home = _home(user)
    config = render_preset(spec, values, home)
    entry = pwd.getpwnam(user)
    pending = home / ".cache" / f"thoth-mcp-{pysecrets.token_hex(6)}.json"
    pending.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(json.dumps(config))
    os.chown(pending, entry.pw_uid, entry.pw_gid)
    steps = [f"trap 'rm -f {pending}' EXIT"]
    if spec.get("install"):
        install = spec["install"]
        steps.append(f'echo "Installing: {install}"')
        steps.append(f'("$HOME/.local/bin/mise" exec go -- {install} || {install})')
    steps.append(f'claude mcp add-json {name} - --scope user < {pending}')
    steps.append(f'echo "Added {name}. New Claude Code sessions will load it."')
    script = "set -e; " + "; ".join(steps)
    return ["runuser", "-u", user, "--", "env", "-i", "LANG=C.UTF-8", f"HOME={home}", f"USER={user}",
            "PATH=" + f"{home}/go/bin:{home}/.local/bin:/usr/local/bin:/usr/bin:/bin", "bash", "-c", script]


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
