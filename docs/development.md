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

## What needs the owner's OK

- Pushing to the fork, opening or updating a PR upstream, and merging into `live`.
- Deploying to workshop: updating `~/assistant` from `fork/live`, restarting the router, `assistant relay deploy`, `assistant addon enable|disable`. Check with `assistant status` that the owner's assistant is asleep before a restart.

## Working with several sessions

- One session = one git worktree = one branch (`up/*` or `own/*`) = one PR: into upstream `main` for `up/*`, into the fork for `own/*`. Never two writing sessions in one checkout.
- The lead session splits the work, writes the briefs, reviews, and merges into `live` one branch at a time. A worker session brings its branch to green tests and stops: it never merges and never touches `live`.
- Contract first: when parallel tasks share an interface, land a small contract branch before starting them.
- After each upstream merge, rebase the open `up/*` and `own/*` branches on upstream `main`.
- Branch context and handoff notes go into the PR description, not into a shared file.
