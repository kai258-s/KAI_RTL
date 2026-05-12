from __future__ import annotations

from dataclasses import dataclass
import os
import re
import subprocess
import sys
from typing import List, Optional, Sequence


@dataclass
class LogicSimResult:
    returncode: int
    success: bool
    output_dir: Optional[str]
    stdout: str
    stderr: str


def run_logic_sim(
    args: Optional[Sequence[str]] = None,
    *,
    cwd: Optional[str] = None,
    timeout: Optional[float] = None,
    python_executable: Optional[str] = None,
) -> LogicSimResult:
    """Run the frozen logic-simulation backend through its stable module CLI."""
    cmd: List[str] = [
        python_executable or sys.executable,
        "-m",
        "logic_sim.orchestrator.run_mvp",
    ]
    if args:
        cmd.extend(str(a) for a in args)
    run_cwd = cwd or os.path.dirname(os.path.dirname(__file__))
    completed = subprocess.run(
        cmd,
        cwd=run_cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    combined = (completed.stdout or "") + "\n" + (completed.stderr or "")
    match = re.search(r"output bundle:\s*(.+)", combined)
    output_dir = match.group(1).strip() if match else None
    return LogicSimResult(
        returncode=completed.returncode,
        success=completed.returncode == 0,
        output_dir=output_dir,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )


__all__ = ["LogicSimResult", "run_logic_sim"]
