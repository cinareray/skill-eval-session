#!/usr/bin/env python3
"""Trigger eval: does the agent load the skill at the right time?

Each query runs `--runs` times (the model is not deterministic). A query
counts as "triggered" if its trigger rate is >= 0.5, and that is compared
with should_trigger.

Examples:
    python3 scripts/run_trigger_eval.py
    python3 scripts/run_trigger_eval.py --runs 1 --only t01,n03
    python3 scripts/run_trigger_eval.py --description "Writes commit messages."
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


def with_description(skill_md: Path, description: str) -> None:
    """Replace the description in the temporary SKILL.md copy (for A/B tests)."""
    text = skill_md.read_text(encoding="utf-8")
    _, front, body = text.split("---", 2)
    name = re.search(r"^name:.*$", front, flags=re.M).group(0)
    indented = "\n  ".join(description.splitlines())
    skill_md.write_text(f"---\n{name}\ndescription: >\n  {indented}\n---{body}", encoding="utf-8")


def triggered_by(skill_name: str):
    def check(call: dict) -> bool:
        inp = call["input"]
        if call["name"] == "Skill":
            return skill_name in str(inp.get("skill", ""))
        if call["name"] == "Read":
            return f"skills/{skill_name}/SKILL.md" in str(inp.get("file_path", ""))
        return False
    return check


def run_one(skill_dir: Path, skill_name: str, query: str, args) -> bool:
    work = make_workdir(skill_dir)
    try:
        if args.description:
            with_description(work / ".claude" / "skills" / skill_dir.name / "SKILL.md", args.description)
        check = triggered_by(skill_name)
        res = run_claude(query, work, model=args.model, timeout=args.timeout,
                         stop_when=check, extra_args=["--max-turns", "3"])
        return any(check(c) for c in res.tool_calls)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skill", default=str(SKILLS_DIR / "commit-message"))
    ap.add_argument("--evals", default=str(ROOT / "evals" / "trigger_evals.json"))
    ap.add_argument("--runs", type=int, default=3, help="runs per query (default 3)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--model", default=None, help="e.g. haiku, sonnet, opus")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--only", default="", help="comma-separated query ids")
    ap.add_argument("--description", default="", help="try this description instead of the one in SKILL.md")
    args = ap.parse_args()

    skill_dir = Path(args.skill).resolve()
    skill_name = read_frontmatter(skill_dir / "SKILL.md")["name"]
    queries = json.loads(Path(args.evals).read_text(encoding="utf-8"))["queries"]
    if args.only:
        wanted = set(args.only.split(","))
        queries = [q for q in queries if q["id"] in wanted]

    jobs = [(q, i) for q in queries for i in range(args.runs)]
    print(f"{skill_name}: {len(queries)} queries x {args.runs} runs = {len(jobs)} runs\n")
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        outcomes = list(pool.map(lambda job: run_one(skill_dir, skill_name, job[0]["query"], args), jobs))

    hits: dict[str, list[bool]] = {}
    for (q, _), hit in zip(jobs, outcomes):
        hits.setdefault(q["id"], []).append(hit)

    rows, tp, fp, fn, tn = [], 0, 0, 0, 0
    for q in queries:
        rate = sum(hits[q["id"]]) / len(hits[q["id"]])
        predicted = rate >= 0.5
        ok = predicted == q["should_trigger"]
        tp += predicted and q["should_trigger"]
        fp += predicted and not q["should_trigger"]
        fn += (not predicted) and q["should_trigger"]
        tn += (not predicted) and not q["should_trigger"]
        correct = sum(hit == q["should_trigger"] for hit in hits[q["id"]])
        rows.append({**q, "trigger_rate": round(rate, 2), "pass": ok,
                     "runs": len(hits[q["id"]]), "correct_runs": correct})
        mark = "✅" if ok else "❌"
        expected = "should load    " if q["should_trigger"] else "should not load"
        short = q["query"].replace("\n", " ")[:60]
        print(f"{mark} {q['id']}  {expected}  rate={rate:.2f}  {short}")

    recall = tp / (tp + fn) if tp + fn else 0.0
    precision = tp / (tp + fp) if tp + fp else 0.0
    accuracy = (tp + tn) / len(queries) if queries else 0.0
    print(f"\nAccuracy {accuracy:.0%} | Recall (no misses) {recall:.0%} | Precision (no false alarms) {precision:.0%}")
    # Task = one query; a run succeeds = the skill was correctly loaded or not loaded.
    ktable = pass_k_table([(r["runs"], r["correct_runs"]) for r in rows], args.runs)
    print("\n  k   pass@k   pass^k   (run succeeds = correct trigger decision)")
    for row in ktable:
        print(f"  {row['k']}   {row['pass@k']:6.0%}   {row['pass^k']:6.0%}")
    if fn:
        print(f"→ the skill did not load for {fn} queries: the description may not cover those phrasings.")
    if fp:
        print(f"→ the skill loaded needlessly for {fp} queries: the description may be too broad.")

    path = save_json("trigger", {
        "skill": skill_name, "model": args.model, "runs": args.runs,
        "description_override": args.description or None,
        "accuracy": accuracy, "recall": recall, "precision": precision, "pass_k": ktable, "results": rows,
    })
    print(f"\nResults: {path}")


if __name__ == "__main__":
    main()
