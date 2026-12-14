---
name: commit-message
description: >
  Writes commit messages in Conventional Commits format from a git diff or
  from a description of a change. Use when the user asks for a commit message,
  wants a diff turned into a commit, or wants an existing commit message
  fixed.
---

# Writing commit messages

## Output format

Return only the commit message, inside a single ```text block. Do not add any
explanation outside the block.

```text
<type>(<scope>): <summary>

<body: what changed and WHY>

<footer>
```

## Rules

1. **type** must be one of: `feat`, `fix`, `docs`, `style`, `refactor`,
   `perf`, `test`, `build`, `ci`, `chore`, `revert`.
   - New behavior → `feat`, bug fix → `fix`, restructuring that does not
     change behavior → `refactor`, documentation only → `docs`.
2. **scope** is optional; if present, use lowercase and hyphens: `(auth)`,
   `(api-client)`.
3. **Summary line**
   - At most 72 characters (including type and scope).
   - Starts with a lowercase letter, no trailing period.
   - Written in English, in the imperative mood: `add`, `fix`, `remove`
     (not `added`, `fixes`).
4. Leave **one blank line** between the summary and the body.
5. The **body** explains why the change was made; lines do not exceed 72
   characters. If the change is one line and self-explanatory, the body may
   be omitted.
6. If there is a **backward-incompatible change** (a public function's
   signature changed, an endpoint or field was removed):
   - add `!` after the type: `feat(api)!: ...`
   - add a footer `BREAKING CHANGE: <what broke, how to migrate>`.
7. If the diff contains several unrelated changes, still write one message,
   but end the body with `Note: this diff could be split into separate commits.`

## Example

Input: a check was added to `login()` that locks the account for 15 minutes
after three wrong passwords.

```text
feat(auth): lock account after three failed login attempts

Brute-force attempts were only rate limited per IP. Locking the account
for 15 minutes after three failures closes that gap.
```
