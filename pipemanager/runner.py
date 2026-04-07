"""
Async subprocess execution with concurrent stdout/stderr readers.
stderr is parsed for tqdm-style progress: regex (\\d+)% on CR-delimited chunks.
"""

from __future__ import annotations

import asyncio
import re
from typing import Callable

TQDM_RE = re.compile(r"(\d+)%")


async def run_script(
    script: str,
    args: list[str],
    on_stdout: Callable[[str], None],
    on_progress: Callable[[int], None],
    on_done: Callable[[int], None],
) -> int:
    """Run *script* with *args* as a subprocess. Callbacks fire on the event loop."""
    proc = await asyncio.create_subprocess_exec(
        script,
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    async def drain_stdout() -> None:
        async for raw in proc.stdout:
            on_stdout(raw.decode(errors="replace").rstrip("\n\r"))

    async def drain_stderr() -> None:
        buf = b""
        while True:
            chunk = await proc.stderr.read(256)
            if not chunk:
                break
            buf += chunk
            # Split on carriage returns; keep trailing partial line in buf
            *parts, buf = buf.split(b"\r")
            for part in parts:
                m = TQDM_RE.search(part.decode(errors="replace"))
                if m:
                    on_progress(int(m.group(1)))

    await asyncio.gather(drain_stdout(), drain_stderr())
    await proc.wait()
    on_done(proc.returncode)
    return proc.returncode


async def run_queue(
    items: list[tuple[str, list[str], str]],
    on_start: Callable[[str], None],
    on_stdout: Callable[[str, str], None],
    on_progress: Callable[[str, int], None],
    on_done: Callable[[str, int], None],
    stop_on_failure: bool = True,
) -> None:
    """Run *(script, args, label)* tuples sequentially. Stops on non-zero exit if requested."""
    for script, args, label in items:
        on_start(label)
        rc = await run_script(
            script,
            args,
            on_stdout=lambda line, lbl=label: on_stdout(lbl, line),
            on_progress=lambda pct, lbl=label: on_progress(lbl, pct),
            on_done=lambda rc, lbl=label: on_done(lbl, rc),
        )
        if stop_on_failure and rc != 0:
            break
