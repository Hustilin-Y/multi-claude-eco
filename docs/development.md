# Developing this fork

This is `Hustilin-Y/multi-claude-eco`, a fork of [korsicheg/multiclaude](https://github.com/korsicheg/multiclaude). These are the fork owner's rules for development sessions (people and Claude Code). They live here, not in the root `CLAUDE.md`: that file is the bot's front-desk prompt in production, and the front desk runs in this folder, so it would also load a `.claude/CLAUDE.md`. Never put development rules into either. On the owner's PC a one-line `CLAUDE.local.md` (not in git) points sessions here.

## Branches

- `main` mirrors upstream `main`. Never commit to it directly.
- `up/*`: work meant for upstream, cut from upstream `main`, offered to korsicheg as a PR into upstream `main`.
- `own/*`: fork-only work, cut from upstream `main` (or from the upstream commit `live` is on, so merging it brings nothing else).
- `live` = upstream `main` plus the `up/*` and `own/*` branches in use. It is the deploy branch: workshop's `~/assistant` tracks `fork/live`. `live` keeps its own `CHANGELOG.md`: every merge into `live` adds an entry there in its own commit.
- There is no `dev` branch and there are no changelog fragments here: the fork follows upstream's flow.
- Private add-ins (local-gpu, work-channels, bambu, cad-workshop) install beside the core from their own repos. Their code never goes into this fork or upstream.

## Tests

`./check` before every commit: the Python tests, the relay's Node tests, ruff and shellcheck (see `ARCHITECTURE.md`, "Code layout and tests"). The tests are Linux-only (their fixtures use `os.sysconf`): on the owner's Windows PC run them in WSL (`wsl -d Ubuntu-24.04`).

## Deploy

Workshop's `~/assistant` is deployed by the owner's `workshop-ops` (private repo, `python workshop_deploy.py deploy multiclaude` on the PC), the one rule for everything on that server:

- Only a commit on a GitHub branch of this fork is deployed: the server fetches `fork` itself. Merge into `live` and push it first. Never deploy a commit that exists only on the PC.
- The server records repo, branch and commit (`/srv/deploy/state/multiclaude.json`), restarts the router and runs a smoke check (`assistant health` hears Telegram). It refuses while an assistant is awake.
- An urgent fix may go out from its pushed `fix/*` or `own/*` branch before it is merged into `live` (`--urgent`, recorded as such). Once it is merged, deploy `live` again; the daily health check reminds the owner.
- `plan` shows what a deploy would do; `rollback` deploys the previous recorded commit. Each deploy needs the owner's OK.

## What needs the owner's OK

A worker session commits and pushes its own `up/*` or `own/*` branch to the fork without asking. Everything else needs the owner's OK in the current session (the lead may relay it, quoting the owner's words):

- Opening or updating a PR upstream (korsicheg's repo is public and not ours), merging into `live`, pushing to `main` or `live`, force-pushing, GitHub settings.
- Deploying to workshop: updating `~/assistant` from `fork/live`, restarting the router, `assistant relay deploy`, `assistant addon enable|disable`. Check with `assistant status` that the owner's assistant is asleep before a restart.

Small changes may go to the owner in one batch for one "yes" (the lead's default, the owner can ask otherwise). A deploy, an upstream PR or a risky merge into `live` gets a five-line card first: what changes for the owner, which parts are touched, what can break, how it was checked, how to roll back.

## Working with several sessions

The owner's other repos share one "Working with several sessions" section (canonical copy: workshop-backup `shared/multi-session-section.md`). This fork has no `dev` branch, so it follows the same rules with its own branch model:

- One session = one git worktree = one branch (`up/*` or `own/*`) = one PR: into upstream `main` for `up/*`, into the fork for `own/*`. Never two writing sessions in one checkout.
- Worktrees made by hand live in `E:\Projects\_wt\multiclaude-<topic>`. Worktrees the desktop app makes stay in its `.claude\worktrees\`.
- The lead session splits the work, writes the briefs, reviews, and merges into `live` one branch at a time, after the owner's OK. A worker session brings its branch to green tests and stops: it never merges and never touches `live`.
- Before starting, check the open PRs and `git worktree list` for work on the same files. A draft PR as a claim only for a task expected to take longer than a day.
- Contract first: when parallel tasks share an interface, land a small contract branch before starting them.
- After each upstream merge, rebase the open `up/*` and `own/*` branches on upstream `main`.
- Large files: when a change touches part of a file of several thousand lines, first move that part into its own module, then change it. In upstream files split only in an `up/*` PR: a split on the fork alone makes every upstream merge conflict.
- Checks: whatever a test can check goes into tests (`./check`). The owner's check list for a change has 3 to 5 points at most, only what can be seen only on the phone or in Telegram.
- Before a deploy of a bigger `live` update: one fresh-context agent reviews the seams and the changed areas. Refresh the project map: workshop-backup `map/README.md` says how.
- Branch context and handoff notes go into the PR description, not into a shared file.
- Not used here: nightly CI, a staging environment, required GitHub reviews.
