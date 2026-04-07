"""
pipemanager CLI — headless pipeline execution.

Usage:
    pipemanager run --data-dir <path> --script <name>
    pipemanager run --data-dir <path> --queue <queue.toml>

queue.toml format:
    [[scripts]]
    name = "data_info"
    # args = [...]   # optional override; otherwise resolved from .pipetags
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tomllib
from pathlib import Path

from pipemanager.config import PROJECT_ROOT, SCRIPTS_TOML
from pipemanager.registry import load_scripts, resolve_args, resolve_script
from pipemanager.runner import run_queue


def cmd_run(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)

    pipetags_path = data_dir / ".pipetags"
    metadata: dict = {}
    if pipetags_path.exists():
        with open(pipetags_path, "rb") as fh:
            metadata = tomllib.load(fh)

    if not SCRIPTS_TOML:
        print("Error: EMOTILITY_CFG env var not set — cannot locate scripts.toml", file=sys.stderr)
        return 1

    scripts = load_scripts(SCRIPTS_TOML)

    if args.script:
        items = _resolve_single(args.script, scripts, metadata, data_dir)
    else:
        items = _resolve_queue_file(args.queue, scripts, metadata, data_dir)

    if items is None:
        return 1

    return asyncio.run(_run_async(items))


def _resolve_single(
    script_name: str,
    scripts: dict,
    metadata: dict,
    data_dir: Path,
) -> list[tuple[str, list[str], str]] | None:
    if script_name not in scripts:
        print(f"Error: script '{script_name}' not found in registry", file=sys.stderr)
        return None
    cfg = scripts[script_name]
    resolved = resolve_args(cfg.get("args", []), metadata, data_dir=str(data_dir))
    script_exec = resolve_script(cfg.get("script", script_name), PROJECT_ROOT)
    return [(script_exec, resolved, script_name)]


def _resolve_queue_file(
    queue_toml: str,
    scripts: dict,
    metadata: dict,
    data_dir: Path,
) -> list[tuple[str, list[str], str]] | None:
    try:
        with open(queue_toml, "rb") as fh:
            queue_data = tomllib.load(fh)
    except OSError as exc:
        print(f"Error reading queue file: {exc}", file=sys.stderr)
        return None

    items = []
    for entry in queue_data.get("scripts", []):
        name = entry["name"]
        if name not in scripts:
            print(f"Warning: script '{name}' not in registry, skipping", file=sys.stderr)
            continue
        cfg = scripts[name]
        if "args" in entry:
            resolved = [a.replace("{data_dir}", str(data_dir)) for a in entry["args"]]
        else:
            resolved = resolve_args(cfg.get("args", []), metadata, data_dir=str(data_dir))
        script_exec = resolve_script(cfg.get("script", name), PROJECT_ROOT)
        items.append((script_exec, resolved, name))
    return items


async def _run_async(items: list[tuple[str, list[str], str]]) -> int:
    final_rc = 0

    def on_start(label: str) -> None:
        print(f"→ running {label}", flush=True)

    def on_stdout(label: str, line: str) -> None:
        print(line, flush=True)

    def on_progress(label: str, pct: int) -> None:
        print(f"\r{label}: {pct}%", end="", flush=True)

    def on_done(label: str, rc: int) -> None:
        nonlocal final_rc
        status = "done ✓" if rc == 0 else f"failed ✗ ({rc})"
        print(f"\n{label}: {status}", flush=True)
        if rc != 0:
            final_rc = rc

    await run_queue(items, on_start, on_stdout, on_progress, on_done)
    return final_rc


def main() -> None:
    parser = argparse.ArgumentParser(prog="pipemanager", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run a script or queue headlessly")
    run_p.add_argument("--data-dir", required=True, metavar="PATH", help="Data directory (must contain .pipetags)")
    group = run_p.add_mutually_exclusive_group(required=True)
    group.add_argument("--script", metavar="NAME", help="Script name from scripts.toml registry")
    group.add_argument("--queue", metavar="FILE", help="Path to a queue.toml file")

    args = parser.parse_args()
    sys.exit(cmd_run(args))


if __name__ == "__main__":
    main()
