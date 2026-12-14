#!/usr/bin/env python3
"""Output eval: when the skill loads, is the result actually better?

Each case runs in two conditions:
  with_skill  : the skill is in the temporary project's .claude/skills folder
  baseline    : same prompt, no skill (or an old version with --baseline)

Every output is then graded with the assertions in evals/output_evals.json.

Examples:
    python3 scripts/run_output_eval.py
    python3 scripts/run_output_eval.py --runs 3 --model haiku
    python3 scripts/run_output_eval.py --baseline skills-v1/commit-message   # regression
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, SKILLS_DIR, make_workdir, pass_k_table, read_frontmatter, run_claude, save_json  # noqa: E402

FENCE = re.compile(r"```[a-zA-Z]*\n(.*?)```", re.S)
CONVENTIONAL = re.compile(r"^[a-z]+(\([a-z0-9-]+\))?!?: \S")


def extract_message(text: str) -> str:
    """Treat the first code block in the reply as the commit message; the whole text if there is none."""
    m = FENCE.search(text)
    return (m.group(1) if m else text).strip()


def judge(rubric: str, message: str, model: str | None) -> tuple[bool, str]:
    """LLM-as-judge for criteria that can't be written as a rule."""
    prompt = (
        "You are evaluating a commit message.\n\n"
        f"Commit message:\n<<<\n{message}\n>>>\n\n"
        f"Question: {rubric}\n\n"
        "First write a one-sentence rationale, then put only PASS or FAIL on the last line."
    )
    work = make_workdir(None)
    try:
        res = run_claude(prompt, work, model=model, timeout=90, extra_args=["--max-turns", "1"])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    last = res.text.strip().splitlines()[-1].upper() if res.text.strip() else ""
    return ("PASS" in last and "FAIL" not in last), res.text.strip()[:300]


def grade(assertion: dict, raw: str, model: str | None) -> tuple[bool, str]:
    msg = extract_message(raw)
    lines = msg.splitlines() or [""]
    subject = lines[0]
    kind = assertion["type"]
    if kind == "subject_regex":
        return bool(re.search(assertion["pattern"], subject)), subject
    if kind == "subject_max_len":
        return len(subject) <= assertion["value"], f"{len(subject)} characters"
    if kind == "subject_no_trailing_period":
        return not subject.rstrip().endswith("."), subject
    if kind == "blank_line_after_subject":
        return len(lines) > 2 and lines[1].strip() == "", repr(lines[1] if len(lines) > 1 else "")
    if kind == "contains":
        return assertion["value"].lower() in msg.lower(), ""
    if kind == "max_line_len":
        longest = max(len(line) for line in lines)
        return longest <= assertion["value"], f"longest line {longest}"
    if kind == "only_message":
        fence = FENCE.search(raw)
        if fence:
            outside = (raw[: fence.start()] + raw[fence.end():]).strip()
            return len(outside) <= 20, f"{len(outside)} characters outside the block"
        return bool(CONVENTIONAL.match(raw.strip())), "no code block"
    if kind == "judge":
        return judge(assertion["rubric"], msg, model)
    raise ValueError(f"unknown assertion type: {kind}")


def run_case(case: dict, condition: str, skill_dir: Path | None, skill_name: str, args) -> dict:
    work = make_workdir(skill_dir)
    try:
        res = run_claude(case["prompt"], work, model=args.model, timeout=args.timeout)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    used_skill = any(
        (c["name"] == "Skill" and skill_name in str(c["input"].get("skill", "")))
        or (c["name"] == "Read" and f"skills/{skill_name}/SKILL.md" in str(c["input"].get("file_path", "")))
        for c in res.tool_calls
    )
    checks = []
    for a in case["assertions"]:
        if a["type"] == "judge" and args.no_judge:
            continue
        ok, evidence = grade(a, res.text, args.judge_model or args.model)
        checks.append({"name": a["name"], "passed": ok, "evidence": evidence})
    return {
        "case": case["id"], "condition": condition, "seconds": res.seconds,
        "skill_used": used_skill, "error": res.error, "output": res.text, "checks": checks,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skill", default=str(SKILLS_DIR / "commit-message"))
    ap.add_argument("--baseline", default="", help="old skill folder to compare against (empty: no skill)")
    ap.add_argument("--evals", default=str(ROOT / "evals" / "output_evals.json"))
    ap.add_argument("--runs", type=int, default=2, help="runs per case and condition")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--model", default=None)
    ap.add_argument("--judge-model", default=None, help="separate model for the judge (e.g. opus)")
    ap.add_argument("--no-judge", action="store_true", help="skip LLM-judge assertions")
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--only", default="")
    args = ap.parse_args()

    skill_dir = Path(args.skill).resolve()
    skill_name = read_frontmatter(skill_dir / "SKILL.md")["name"]
    base_dir = Path(args.baseline).resolve() if args.baseline else None
    base_label = "old_skill" if base_dir else "baseline"
    cases = json.loads(Path(args.evals).read_text(encoding="utf-8"))["cases"]
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]

    jobs = [(c, cond, d) for c in cases for cond, d in (("with_skill", skill_dir), (base_label, base_dir))
            for _ in range(args.runs)]
    print(f"{skill_name}: {len(cases)} cases x 2 conditions x {args.runs} runs = {len(jobs)} runs\n")
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        runs = list(pool.map(lambda j: run_case(j[0], j[1], j[2], skill_name, args), jobs))

    # Summary: pass rate of both conditions per assertion
    summary: dict[str, dict[str, dict[str, list[bool]]]] = {}
    for r in runs:
        for chk in r["checks"]:
            summary.setdefault(r["case"], {}).setdefault(chk["name"], {}).setdefault(r["condition"], []).append(chk["passed"])

    def rate(xs: list[bool]) -> float:
        return sum(xs) / len(xs) if xs else 0.0

    md = [f"# Output eval: {skill_name}\n", f"| case | assertion | with_skill | {base_label} | |", "|---|---|---|---|---|"]
    totals = {"with_skill": [], base_label: []}
    for case_id, per_assert in summary.items():
        for name, conds in per_assert.items():
            w, b = rate(conds.get("with_skill", [])), rate(conds.get(base_label, []))
            totals["with_skill"] += conds.get("with_skill", [])
            totals[base_label] += conds.get(base_label, [])
            note = "not discriminating" if w == b == 1.0 else ("⚠ regressed" if w < b else "")
            md.append(f"| {case_id} | {name} | {w:.0%} | {b:.0%} | {note} |")

    w_all, b_all = rate(totals["with_skill"]), rate(totals[base_label])
    used = [r["skill_used"] for r in runs if r["condition"] == "with_skill"]
    secs = {c: [r["seconds"] for r in runs if r["condition"] == c] for c in totals}
    md += [
        "",
        f"**Overall pass rate:** with_skill {w_all:.0%} · {base_label} {b_all:.0%} · difference {w_all - b_all:+.0%}",
        f"**Skill actually loaded:** in {sum(used)}/{len(used)} with_skill runs",
        f"**Average time:** with_skill {sum(secs['with_skill'])/max(len(secs['with_skill']),1):.1f} s · "
        f"{base_label} {sum(secs[base_label])/max(len(secs[base_label]),1):.1f} s",
    ]
    # Task = one case; a run succeeds = ALL assertions passed in that run.
    md += ["", "## pass@k and pass^k", "",
           "A run succeeds when every assertion passed in that run.", "",
           f"| k | with_skill pass@k | with_skill pass^k | {base_label} pass@k | {base_label} pass^k |",
           "|---|---|---|---|---|"]
    ktables = {}
    for cond in ("with_skill", base_label):
        counts = []
        for case in cases:
            rs = [r for r in runs if r["case"] == case["id"] and r["condition"] == cond]
            ok = sum(1 for r in rs if not r["error"] and all(c["passed"] for c in r["checks"]))
            counts.append((len(rs), ok))
        ktables[cond] = pass_k_table(counts, args.runs)
    for a, b in zip(ktables["with_skill"], ktables[base_label]):
        md.append(f"| {a['k']} | {a['pass@k']:.0%} | {a['pass^k']:.0%} | {b['pass@k']:.0%} | {b['pass^k']:.0%} |")
    errors = [r for r in runs if r["error"]]
    if errors:
        md.append(f"\n⚠ {len(errors)} runs failed; see the 'error' field in the JSON file.")
    report = "\n".join(md)
    print(report)

    path = save_json("output", {"skill": skill_name, "model": args.model, "baseline": base_label,
                                "pass_k": ktables, "runs": runs})
    md_path = path.with_suffix(".md")
    md_path.write_text(report + "\n", encoding="utf-8")
    print(f"\nResults: {path}\nReport:  {md_path}")


if __name__ == "__main__":
    main()
