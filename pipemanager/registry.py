"""
Script registry: load scripts.toml, match scripts to tags, resolve args and paths.
"""

from __future__ import annotations

import shutil
import tomllib
from pathlib import Path


def load_scripts(scripts_toml: str) -> dict:
    """Parse scripts.toml and return the full registry dict."""
    with open(scripts_toml, "rb") as fh:
        return tomllib.load(fh)


def match_scripts(tag: str, scripts: dict, tab: str = "") -> list[tuple[str, dict]]:
    """Return [(name, config)] for every script whose *consumes* tags are all present.

    *consumes*     — ALL listed tags must be present (AND logic).
    *consumes_any* — AT LEAST ONE listed tag must be present (OR logic).
    If *tab* is given, also require cfg['tab'].lower() == tab.lower().
    """
    tag_set = {tag} if tag else set()
    result = []
    for name, cfg in scripts.items():
        consumes = cfg.get("consumes", [])
        consumes_any = cfg.get("consumes_any", [])
        if consumes and not set(consumes).issubset(tag_set):
            continue
        if consumes_any and not tag_set.intersection(consumes_any):
            continue
        if tab and cfg.get("tab", "").lower() != tab.lower():
            continue
        result.append((name, cfg))
    return result


def resolve_args(args: list[str], metadata: dict, data_dir: str = "") -> list[str]:
    """Substitute {field} placeholders from metadata (and optionally data_dir).

    When data_dir is empty, {data_dir} placeholders are left unresolved so they
    can be substituted at run time from the currently selected data directory.
    Unknown keys are left as-is; empty strings remain empty (user-fill sentinel).
    """
    fmt_kwargs: dict = dict(**metadata)
    if data_dir:
        fmt_kwargs["data_dir"] = data_dir
    resolved = []
    for arg in args:
        if isinstance(arg, str):
            try:
                resolved.append(arg.format(**fmt_kwargs))
            except (KeyError, ValueError):
                resolved.append(arg)
        else:
            resolved.append(str(arg))
    return resolved


def resolve_script(script: str, project_root: str) -> str:
    """Find *script* on PATH, or in project_root/bin/, or relative to project_root."""
    if Path(script).is_absolute():
        return script
    found = shutil.which(script)
    if found:
        return found
    if project_root:
        bin_path = Path(project_root) / "bin" / script
        if bin_path.exists():
            return str(bin_path)
        rel_path = Path(project_root) / script
        if rel_path.exists():
            return str(rel_path)
    return script  # fall through; subprocess will report the error clearly
