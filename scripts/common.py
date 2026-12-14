"""Shared helpers: set up a temporary project folder and run `claude -p`.

Every run happens in an empty, temporary folder. In the "with skill" condition
the skill is copied to `.claude/skills/<name>/SKILL.md`; in the baseline
condition the folder stays empty. That way the only difference between the
two conditions is the skill itself.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"
RESULTS_DIR = ROOT / "results"


@dataclass
class RunResult:
    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    seconds: float = 0.0
    timed_out: bool = False
    error: str = ""


def read_frontmatter(skill_md: Path) -> dict:
    """Read name and description from SKILL.md frontmatter (no dependencies)."""
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"{skill_md}: no frontmatter")
    end = lines.index("---", 1)
    meta, key, buf = {}, None, []
    for line in lines[1:end]:
        if line and not line.startswith(" ") and ":" in line:
            if key:
                meta[key] = " ".join(buf).strip()
            key, value = line.split(":", 1)
            key, value = key.strip(), value.strip()
            buf = [] if value in (">", "|", ">-", "|-") else [value]
        elif key:
            buf.append(line.strip())
    if key:
        meta[key] = " ".join(buf).strip()
    return meta


def make_workdir(skill_dir: Path | None) -> Path:
    """Create a temporary project folder; copy the skill into it if given."""
    work = Path(tempfile.mkdtemp(prefix="skill-eval-"))
    (work / ".claude").mkdir()
    if skill_dir is not None:
        target = work / ".claude" / "skills" / skill_dir.name
        shutil.copytree(skill_dir, target)
    return work


def run_claude(
    prompt: str,
    workdir: Path,
    model: str | None = None,
    timeout: int = 180,
    stop_when=None,
    extra_args: list[str] | None = None,
) -> RunResult:
    """Run `claude -p` and read its stream-json events.

    If stop_when(tool_call) returns True the process is stopped early (in the
    trigger test there is no need to wait once the skill has been loaded).
    """
    cmd = [
        "claude", "-p", prompt,
        "--output-format", "stream-json", "--verbose",
        # Don't load user settings (e.g. skills in ~/.claude): only the
        # temporary project's .claude folder applies.
        "--setting-sources", "project",
    ]
    if model:
        cmd += ["--model", model]
    cmd += extra_args or []

    # Allow nesting when run from inside a Claude Code session.
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    result = RunResult()
    start = time.time()
    proc = subprocess.Popen(
        cmd, cwd=workdir, env=env, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        for line in proc.stdout:
            if time.time() - start > timeout:
                result.timed_out = True
                break
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "assistant":
                for block in event.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use":
                        call = {"name": block.get("name"), "input": block.get("input", {})}
                        result.tool_calls.append(call)
                        if stop_when and stop_when(call):
                            return result
            elif event.get("type") == "result":
                result.text = event.get("result", "") or ""
                if event.get("is_error"):
                    result.error = result.text
                break
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if proc.returncode not in (0, None, -9) and not result.text and not result.error:
            result.error = (proc.stderr.read() or "").strip()[:500]
        result.seconds = round(time.time() - start, 1)
    return result


def save_json(name: str, data) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = RESULTS_DIR / f"{name}-{stamp}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# --- pass@k and pass^k ------------------------------------------------------
# n: how many times a task was run, c: how many of those runs succeeded.
# Both are unbiased estimators over all k-subsets of the n runs.

def pass_at_k(n: int, c: int, k: int) -> float:
    """Probability that AT LEAST ONE of k runs succeeds: 1 - C(n-c, k) / C(n, k)."""
    from math import comb
    if n - c < k:
        return 1.0
    return 1.0 - comb(n - c, k) / comb(n, k)


def pass_hat_k(n: int, c: int, k: int) -> float:
    """Probability that ALL k runs succeed: C(c, k) / C(n, k)."""
    from math import comb
    return comb(c, k) / comb(n, k)


def pass_k_table(counts: list[tuple[int, int]], max_k: int) -> list[dict]:
    """Mean pass@k and pass^k for k=1..max_k from a per-task list of (n, c)."""
    rows = []
    for k in range(1, max_k + 1):
        valid = [(n, c) for n, c in counts if n >= k]
        if not valid:
            break
        rows.append({
            "k": k,
            "pass@k": sum(pass_at_k(n, c, k) for n, c in valid) / len(valid),
            "pass^k": sum(pass_hat_k(n, c, k) for n, c in valid) / len(valid),
        })
    return rows
