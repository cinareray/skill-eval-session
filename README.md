# SKILL.md Eval Workshop

**You wrote a skill. How do you know it works?**

This repo is a hands-on session that shows how to test a `SKILL.md` file in
three layers. It uses a small `commit-message` skill as the example; you can
apply the same method to your own skills.

| Layer | Question | Script |
|---|---|---|
| 1. Triggering | Does the agent load the skill for the right requests, and only for them? | `run_trigger_eval.py` |
| 2. Output | When the skill loads, is the result actually better than without it? | `run_output_eval.py` |
| 3. Regression | Is the new version better than the old one? On every model? | `run_output_eval.py --baseline` / `--model` |
| + Consistency | Does it succeed every time, not just once? (pass@k, pass^k) | built into both scripts |

Duration: about 60–90 minutes.

---

## Setup

Requirements:

- Python 3.10+ (no extra packages)
- The [Claude Code](https://code.claude.com/docs/en/overview) CLI, logged in (the `claude` command must work)

```bash
git clone https://github.com/cinareray/skill-eval-session.git
cd skill-eval-session
claude -p "hello"          # does the CLI work?
```

> **Cost note:** Every test makes a real model call through `claude -p` and
> counts against your usage. A full trigger eval is 20 queries × 3 runs = 60
> calls; a full output eval is 5 cases × 2 conditions × 2 runs = 20 calls
> (plus judge calls). Start small with `--runs 1 --only ...`. For pass@k and
> pass^k the number of runs must be at least k: `--runs 5` multiplies the
> call count accordingly.

### How the scripts work

Every run happens in an empty, temporary folder. In the "with skill"
condition the skill is copied to `.claude/skills/commit-message/SKILL.md`; in
the baseline condition the folder is empty. `--setting-sources project`
disables your personal settings (including skills under `~/.claude`), so the
only difference between the two conditions is the skill under test.

A skill counts as loaded when the agent calls the `Skill` tool for it or reads
its `SKILL.md` file.

```
skills/commit-message/SKILL.md   the skill under test
evals/trigger_evals.json         20 trigger queries (10 should load, 10 should not)
evals/output_evals.json          5 output cases and their assertions
scripts/                         eval scripts
results/                         results (JSON + Markdown), git-ignored
```

### Sample results (December 2026, default model, 5 runs per test)

| Test | Result |
|---|---|
| Triggering, current description (20 queries) | Recall 100% · Precision 100% · pass^5 100% |
| Triggering, `"Helps with Git."` | Recall 100% · Precision 91% · pass@5 100% · pass^5 90% |
| Output, with vs without skill (5 cases) | 100% vs 62% of assertions. 9 of 16 assertions passed in both conditions |
| Output, per-case pass^5 | with skill 100% · without skill 0% |

Your numbers will vary with model and version; seeing that variation is the
point.

---

## Part 0 — Why evals? (10 min)

Skills break in two separate places:

1. **They never load.** At startup the agent sees only `name` and
   `description`. If the description doesn't cover the request, the
   instructions are never read, no matter how good they are.
2. **They load but change nothing.** The model does what it already knew; the
   skill just burns tokens.

Trying two prompts and calling it done catches neither: the model doesn't
make the same decision every time, and a single sample is luck.

**Rule:** Write evals *before* the skill, or right alongside it. If you don't
know what you're measuring, you can't know what you're fixing.

---

## Part 1 — Trigger eval (20 min)

Open `evals/trigger_evals.json`. It has two kinds of queries:

- **`should_trigger: true`**: the same need in different phrasings: formal,
  casual, English, never naming the skill.
- **`should_trigger: false`**: *near misses*. These queries contain "git",
  "diff" or "commit" but don't ask for a commit message (rebase, PR
  description, changelog, commit-msg hook…).

> ❌ Unrelated negatives like "write a Fibonacci function" measure nothing;
> every description passes them.

Run it:

```bash
python3 scripts/run_trigger_eval.py                          # 20 queries × 3 runs
python3 scripts/run_trigger_eval.py --runs 1 --only t01,n01  # quick check
```

Look at two numbers in the output:

- **Recall (no misses):** of the queries that should load the skill, how many
  did? If it's low, the description is too narrow or doesn't use the user's
  words.
- **Precision (no false alarms):** of the queries that loaded the skill, how
  many should have? If it's low, the description is too broad.

Each query runs 3 times and counts as "loaded" if its trigger rate is ≥ 0.5.
Rates like 0.33 or 0.67 mean the description is undecided for that phrasing.

### Exercise 1.1 — A bad description

Swap the description temporarily, without editing the file:

```bash
python3 scripts/run_trigger_eval.py --description "Helps with Git."
```

Which negative queries now load the skill? Why?

### Exercise 1.2 — Your own tricky query

Add two queries to `trigger_evals.json` that could fool the skill (one should
load it, one should not) and run again.

> **Overfitting warning:** If you keep tuning the description against the
> same 20 queries, you get a description that memorizes those 20 queries.
> Hold out part of the set (say 40%), tune on the rest, and measure on the
> held-out part. Anthropic's `skill-creator` skill automates this loop (see
> the references below).

---

## Part 2 — Output eval (25 min)

In `evals/output_evals.json`, each case has a prompt and a list of
assertions. Each case runs in two conditions:

- **with_skill:** skill installed
- **baseline:** no skill, same prompt

```bash
python3 scripts/run_output_eval.py
python3 scripts/run_output_eval.py --no-judge     # skip LLM-judge assertions
```

### Writing good assertions

1. **Make them measurable.** Not "is the message good?" but "is the subject
   line ≤ 72 characters?", "is there a `BREAKING CHANGE:` footer?".
2. **Use an LLM judge when a rule won't do** (`"type": "judge"`), but keep
   the question narrow enough for a yes/no answer: "Does the message say how
   to migrate from the old field to the new one?"
3. **Make them discriminate.** The report marks assertions that pass 100% in
   both conditions as `not discriminating`. They don't
   measure the skill's value: write a harder case or drop the assertion.
4. **Keep them independent.** If the "imperative mood" check also requires a
   `feat:` prefix, both checks fail when the type is wrong and you can't tell
   which problem you have.

### Exercise 2.1 — Read the report

Open `results/output-*.md`:

- Which assertions don't discriminate? That means the model already knows
  those rules without the skill. Could you remove that part of the skill and
  save tokens?
- Which assertions does the skill actually move?
- If the "was the skill actually loaded" line isn't 100%, go back to Part 1
  before interpreting any output difference.

### Exercise 2.2 — Read the outputs yourself

Numbers don't show everything. Read a few `output` fields in
`results/output-*.json`: is there a problem the assertions miss? If so, turn
it into a new assertion.

---

## Part 2.5 — Consistency: pass@k and pass^k (15 min)

The model isn't deterministic. Run the same request five times and you may
get three right and two wrong. A single success rate (60%) mixes up two
different questions:

- *"Can it do this **at least once**?"* → **pass@k**
- *"Does it do this **every time**?"* → **pass^k** (read "pass hat k")

### Definitions

Say you ran a task **n** times and it succeeded **c** times (k ≤ n).

**pass@k:** the probability that *at least one* of k randomly chosen runs
succeeds. This is the metric used in code generation benchmarks (HumanEval).

$$
\text{pass@}k \;=\; \mathop{\mathbb{E}}_{\text{tasks}}\left[\,1-\frac{\binom{n-c}{k}}{\binom{n}{k}}\,\right]
$$

**pass^k:** the probability that *all* of k randomly chosen runs succeed.
Agent benchmarks (τ-bench) use it to measure reliability.

$$
\text{pass}^k \;=\; \mathop{\mathbb{E}}_{\text{tasks}}\left[\,\frac{\binom{c}{k}}{\binom{n}{k}}\,\right]
$$

In plain text:

```
pass@k = mean( 1 - C(n-c, k) / C(n, k) )    # at least one succeeds
pass^k = mean( C(c, k) / C(n, k) )          # all succeed
C(a, b) = a choose b,  0 if a < b
```

### How to read them

- **At k = 1 they're equal:** both are `c / n`, the plain success rate.
- **As k grows, pass@k rises and pass^k falls.** The wider the gap, the less
  consistent the model. No gap means the result is either always right or
  always wrong.
- **Intuition:** for independent runs with success probability p,
  pass@k ≈ 1 − (1 − p)^k and pass^k ≈ p^k. With p = 0.8,
  pass@3 ≈ 99% and pass^3 ≈ 51%. The same "80% success" can mean "it can
  almost always do it" or "getting all three runs right is a coin flip".
- Why not just compute `(c/n)^k`? With small n that estimate is biased. The
  combinatorial formula averages over every k-subset of the n runs and is
  unbiased.

### A real example from this repo

With the weak description, query `n03` ("compare Conventional Commits and
gitmoji") wrongly loaded the skill in 3 of 5 runs. So the right decision was
made in c = 2 of n = 5 runs:

| k | pass@k | pass^k |
|---|---|---|
| 1 | 40% | 40% |
| 2 | 70% | 10% |
| 3 | 90% | 0% |
| 5 | 100% | 0% |

Looking at pass@3, everything seems fine, yet the chance of getting all three
runs right is zero.

The baseline outputs show both kinds of failure. Four of the five cases failed
in every run: the error isn't random, it's a habit, and that habit is exactly
what the skill fixes. The breaking-change case passed in 3 of 5 runs, so the
baseline's pass@k plateaus at 20% while its pass^k falls from 12% to 0%. With
the skill, both stay at 100%.

### Which one for skills?

For most skills, **pass^k** is what matters. Users want a correct commit
message every time, not once in five tries. pass@k answers "can the skill do
this at all?", which is useful for, say, the first draft of a new skill.

### What counts as a successful run here?

| Script | Task | A run succeeds if… |
|---|---|---|
| `run_trigger_eval.py` | one query | the skill was correctly loaded or correctly not loaded |
| `run_output_eval.py` | one case | **every** assertion of the case passed in that run |

Both scripts print the table for k = 1 … `--runs` automatically. The math
lives in `pass_at_k()` and `pass_hat_k()` in `scripts/common.py`:

```python
from math import comb

def pass_at_k(n, c, k):
    if n - c < k:
        return 1.0
    return 1.0 - comb(n - c, k) / comb(n, k)

def pass_hat_k(n, c, k):
    return comb(c, k) / comb(n, k)
```

### Exercise 2.3 — Measure the gap

```bash
python3 scripts/run_output_eval.py --runs 5
python3 scripts/run_trigger_eval.py --runs 5 --description "Helps with Git."
```

- Is the with_skill vs baseline gap larger at pass^5 than at pass^1?
- With the weak description, where does the gap between pass@k and pass^k
  open up?
- Find the cases with a wide gap and read their outputs. Inconsistency
  usually points to where the instructions are ambiguous.

---

## Part 3 — Regression and models (15 min)

### Exercise 3.1 — Against the old version

Copy the skill before you change it, then make your change:

```bash
mkdir -p skills-v1 && cp -r skills/commit-message skills-v1/
# change or delete a rule in skills/commit-message/SKILL.md
python3 scripts/run_output_eval.py --baseline skills-v1/commit-message
```

Any row marked `⚠ regressed` in the report means the new
version is worse than the old one on that point.

### Exercise 3.2 — Different models

A skill can be unnecessary on a large model and essential on a small one:

```bash
python3 scripts/run_output_eval.py --model haiku
python3 scripts/run_output_eval.py --model opus
python3 scripts/run_trigger_eval.py --model haiku
```

Test on every model the skill will run on.

---

## Part 4 — Your own skill (remaining time)

1. Put your skill under `skills/<name>/SKILL.md`.
2. Write your own `trigger_evals.json` and `output_evals.json` under `evals/`
   (same format).
3. Run:

```bash
python3 scripts/run_trigger_eval.py --skill skills/<name> --evals evals/<name>_trigger.json
python3 scripts/run_output_eval.py  --skill skills/<name> --evals evals/<name>_output.json
```

Supported assertion types: `subject_regex`, `subject_max_len`,
`subject_no_trailing_period`, `blank_line_after_subject`, `contains`,
`max_line_len`, `only_message`, `judge`. Add your own type in the `grade()`
function in `scripts/run_output_eval.py`.

---

## Checklist

- [ ] 8–10 should-load and 8–10 should-not-load queries; negatives are near misses
- [ ] Every query runs at least 3 times
- [ ] Reliability measured with pass^k (k ≥ 3), gap tracked against pass@k
- [ ] Every output case runs with and without the skill
- [ ] Assertions are measurable and discriminating
- [ ] Some outputs were read by a human
- [ ] The old version was copied before changing the skill
- [ ] Tested on every model it will be used with

## References

- Anthropic, *Skill authoring best practices*:
  https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
- Chen et al. (2021), *Evaluating Large Language Models Trained on Code*
  (pass@k and its unbiased estimator): https://arxiv.org/abs/2107.03374
- Yao et al. (2024), *τ-bench* (pass^k): https://arxiv.org/abs/2406.12045
- Anthropic's `skill-creator` skill (eval, benchmark and description
  optimization loop): https://github.com/anthropics/skills

## License

MIT. See [LICENSE](LICENSE) for details.
