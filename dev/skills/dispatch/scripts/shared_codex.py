import difflib
import hashlib
import json
import os
import re
import stat
import subprocess
import tomllib
from pathlib import Path

from codex_app_server import request
from pinned_wave import CATALOG, MANIFEST, TIMEOUT, catalog_plugins, command

LABEL = "dispatch_shared_codex"
SNAPSHOT_LABEL = "dispatch_shared_codex_snapshot"
MARKET = "kadragon"
PENDING = {"modified", "untrusted"}
MARKETPLACE_CATALOGS = (CATALOG, ".agents/plugins/api_marketplace.json",
                        ".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json")


def guard_enabled(home, cwd):
    """Read the installed guard's settings without starting a cache refresher."""
    plugin_id = f"guard@{MARKET}"

    def settings(path):
        try:
            with path.open("rb") as stream:
                config = tomllib.load(stream)
        except FileNotFoundError:
            return None, None
        enabled = config.get("plugins", {}).get(plugin_id, {}).get("enabled")
        return enabled, config.get("features", {}).get("plugins")

    enabled, plugins = settings(home / "config.toml")
    if enabled is not True or plugins is False:
        return False
    # A project can disable shared guards. Do not use a project's settings to
    # override a disabled user installation or depend on its trust status.
    for directory in (cwd, *cwd.parents):
        enabled, plugins = settings(directory / ".codex/config.toml")
        if enabled is False or plugins is False:
            return False
        if (directory / ".git").exists():
            break
    return True


def cache_label(home):
    identity = os.path.normcase(str(home.resolve()))
    return f"{LABEL}={hashlib.sha256(identity.encode()).hexdigest()[:16]}"


def is_commit(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value) is not None


def remote_head(repo):
    git = ["git", "-C", str(repo)]
    command([*git, "fetch", "origin"])
    head = command([*git, "ls-remote", "--exit-code", "origin", "HEAD"]).strip()
    match = re.fullmatch(r"([0-9a-f]{40}|[0-9a-f]{64})	HEAD", head)
    if match is None:
        raise ValueError("cannot resolve the marketplace default branch commit")
    return match[1]


def configured_marketplaces(path):
    try:
        config = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return config.get("marketplaces") or {}


def marketplace_pin(home):
    """Return the commit the home's configured marketplace is pinned to, or None when it floats."""
    ref = configured_marketplaces(home / "config.toml").get(MARKET, {}).get("ref")
    return ref if is_commit(ref) else None


def verify_git_marketplace_pins(home, cwd, pin):
    home_config = (home / "config.toml").resolve()
    marketplaces = configured_marketplaces(home_config)
    for directory in (cwd, *cwd.parents):
        path = directory / ".codex/config.toml"
        if path.resolve() != home_config and configured_marketplaces(path):
            raise ValueError(f"cannot verify project marketplace overrides in {path}")
    if marketplaces.get(MARKET, {}).get("ref") != pin or marketplaces[MARKET].get("source_type") != "git":
        raise ValueError(f"cannot verify the configured {MARKET} Git marketplace pin")

    snapshots = {}
    for name, marketplace in marketplaces.items():
        if marketplace.get("source_type") != "git":
            continue
        commit = marketplace.get("ref")
        if not is_commit(commit):
            raise ValueError(f"Git marketplace {name!r} is not pinned to a full commit")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            raise ValueError(f"cannot verify Git marketplace name {name!r}")
        root = home / ".tmp" / "marketplaces" / name
        snapshot = json.loads((root / ".codex-marketplace-install.json").read_text(encoding="utf-8"))
        expected = {"source_type": "git", "source": marketplace["source"], "ref_name": commit,
                    "sparse_paths": marketplace.get("sparse_paths", []), "revision": commit}
        catalog = next((root / path for path in MARKETPLACE_CATALOGS if (root / path).is_file()), None)
        if snapshot != expected or catalog is None or json.loads(catalog.read_text(encoding="utf-8"))["name"] != name:
            raise ValueError(f"installed checkout for Git marketplace {name!r} does not match its pin")
        snapshots[name] = expected
    return snapshots


def cache_snapshot_label(snapshots, versions):
    data = json.dumps({"marketplaces": snapshots, "versions": versions}, sort_keys=True)
    return f"{SNAPSHOT_LABEL}={hashlib.sha256(data.encode()).hexdigest()}"


MARKET_HEADER = re.compile(r"""\s*\[\s*marketplaces\s*\.\s*(?:kadragon|"kadragon"|'kadragon')\s*\]\s*(?:#.*)?""")


def pin_marketplace(home, commit):
    """Set `ref` of the configured marketplace to a full commit, keeping the rest of the file.

    Returns the previous file text so a failed upgrade can put the old ref back.
    """
    path = (home / "config.toml").resolve()
    try:
        original = path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        original = ""
    lines = original.splitlines(keepends=True)
    start = next((index for index, line in enumerate(lines) if MARKET_HEADER.fullmatch(line.rstrip("\r\n"))), None)
    if start is None:
        raise ValueError(f"{path} has no [marketplaces.{MARKET}] section; add the marketplace to this Codex home first")
    end = next((index for index in range(start + 1, len(lines)) if lines[index].lstrip().startswith("[")), len(lines))
    eol = "\r\n" if lines[start].endswith("\r\n") else "\n"
    pin = f'ref = "{commit}"{eol}'
    for index in range(start + 1, end):
        if re.match(r"\s*ref\s*=", lines[index]):
            lines[index] = pin
            break
    else:
        if not lines[start].endswith("\n"):
            lines[start] += eol
        lines.insert(start + 1, pin)
    text = "".join(lines)
    if tomllib.loads(text)["marketplaces"][MARKET].get("ref") != commit:
        raise ValueError(f"cannot pin {path}: the [marketplaces.{MARKET}] section did not take the ref")
    write_config(path, text)
    return original


def write_config(path, text):
    """Replace `path` (a symlink's target) keeping its permissions; never exposes the text more widely."""
    path = path.resolve()
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    temporary = path.with_name(path.name + ".dispatch-tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    os.chmod(temporary, mode)
    temporary.replace(path)


def ensure_commit(repo, commit):
    """Fetch only when the checkout lacks the pinned commit."""
    git = ["git", "-C", str(repo)]
    try:
        command([*git, "cat-file", "-e", f"{commit}^{{commit}}"])
    except subprocess.CalledProcessError:
        command([*git, "fetch", "origin"])
        try:
            command([*git, "cat-file", "-e", f"{commit}^{{commit}}"])
        except subprocess.CalledProcessError:
            raise ValueError(f"the pinned marketplace commit {commit} is not in {repo}") from None


def remote_versions(repo, installed, commit=None):
    git = ["git", "-C", str(repo)]
    if commit is None:
        commit = remote_head(repo)
    names = catalog_plugins(json.loads(command([*git, "show", f"{commit}:{CATALOG}"])))
    selected = set(names) & installed.keys()
    if not selected:
        raise ValueError("no installed kadragon plugins; install the intended plugins before preparing the wave")
    if "dev" in selected and "guard" in names and "guard" not in installed:
        raise ValueError("install and enable guard@kadragon before preparing this wave")
    return {
        name: json.loads(command([*git, "show", f"{commit}:{name}/{MANIFEST}"]))["version"]
        for name in names if name in selected
    }


def inventory(binary, home, cwd, versions, *, require_guard=False):
    response = request(binary, home, "hooks/list", {"cwds": [str(cwd)]},
                       timeout=TIMEOUT, cwd=cwd, experimental=True)
    [group] = response["data"]
    if Path(group["cwd"]).resolve() != cwd or group["errors"] or group["warnings"]:
        raise ValueError("Codex hook inventory is incomplete for the target directory")
    hooks = []
    sources = {}
    relevant = {}
    for hook in group["hooks"]:
        name, _, market = (hook.get("pluginId") or "").partition("@")
        if require_guard and market == MARKET and name == "guard" and not hook["enabled"]:
            raise ValueError("a guard@kadragon hook is disabled in the target directory")
        if market == MARKET and hook["enabled"]:
            root = (home / "plugins/cache" / MARKET / name / versions[name]).resolve()
            manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
            source = (root / manifest.get("hooks", "hooks/hooks.json")).resolve()
            if hook["source"] != "plugin" or not source.is_relative_to(root) or Path(hook["sourcePath"]).resolve() != source:
                raise ValueError(f"Codex loaded {name} hooks outside the expected plugin version")
            sources[name] = (root, source)
            relevant.setdefault(name, []).append(hook["trustStatus"])
        if hook["enabled"] and hook["trustStatus"] in PENDING:
            hooks.append({field: hook.get(field) for field in (
                "key", "pluginId", "sourcePath", "eventName", "matcher", "command", "trustStatus",
            )})
    if require_guard and "guard" not in sources:
        raise ValueError("no active guard@kadragon hooks in the target directory")
    snapshot = {
        name: {"version": versions[name], "trusted": all(state == "trusted" for state in relevant[name]),
               "files": hook_files(root, source)}
        for name, (root, source) in sources.items()
    }
    return hooks, snapshot


def hook_files(root, source):
    files = {source.relative_to(root).as_posix(): source.read_text(encoding="utf-8")}
    for path in sorted((root / "hooks").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            if not path.resolve().is_relative_to(root):
                raise ValueError("hook file leads outside the installed plugin")
            files[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
    return files


def trusted_diff(pending, snapshot, baseline):
    plugins = {(hook["pluginId"] or "").split("@", 1)[0] for hook in pending
               if (hook["pluginId"] or "").endswith(f"@{MARKET}")}
    result = {}
    for name in sorted(plugins):
        if name not in baseline:
            result[name] = {"reason": "no locally recorded trusted hook contents"}
            continue
        before, after = baseline[name], snapshot[name]
        diff = []
        for path in sorted(before["files"].keys() | after["files"].keys()):
            old = before["files"].get(path, "").splitlines()
            new = after["files"].get(path, "").splitlines()
            diff.extend(difflib.unified_diff(old, new, f"{before['version']}/{path}",
                                             f"{after['version']}/{path}", lineterm=""))
        result[name] = {"trusted_version": before["version"], "current_version": after["version"],
                        "diff": "\n".join(diff)}
    return result
