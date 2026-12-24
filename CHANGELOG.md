# Changelog

What changed on `live`, the fork's deploy branch: korsicheg/multiclaude's `main` plus the topic branches merged into it. Newest first.

## 2026-12-24

**The bot restarts onto system updates without full sudo** (`fix/updates-without-root`). The router asked `sudo needrestart` which services run replaced libraries and restarted them with `systemctl restart --no-block`. On a machine where the bot's user may run only a few commands both were refused, without a word in the log. It now looks at its own processes in `/proc`, and restarts with the plain `systemctl restart assistant` such a user is allowed. Router restart.

**Upstream `main` up to `0c7d2ad` merged** (`merge/upstream-2026-12`), its take of the fork's own pull requests (korsicheg/multiclaude#7 to #12) in place of the branches `live` had. New from upstream:

- `tg`, `slack` and `assistant` print their usage for `--help` instead of sending it to the person, and a job's answer ending on a NOTHING line sends nothing.
- Scheduled jobs' messages wait for a pause in the talk (`--now` for what can't), and restarts onto system updates wait until everyone is idle.
- `/clear` says which messages Telegram no longer lets a bot delete. The new `chat-tidy` add-in (off) deletes a person's messages just before they turn 48 hours old.
- `assistant tell`: a program hands a person's assistant a message. `takeover --watch`: the browser's live page, view only, and a Paste box for phones.
- The control panel is the Settings tab, and a person's users.json entry can add web pages as tabs (`panel_tabs`). Plan limits say how old they are, and a plan with no 5-hour limit is read right.

`assistant install`, then `assistant relay deploy`, which restarts the router.

Three fixes from the review of 24 Dec 2026 (`fix/forwards-dialogs-access`):

- **A forwarded message is no longer called the person's own request.** The header names who it is from and says these are not the person's words; sent together with a comment, its text is quoted. A forwarded `/plugin install …`, `/mcp add …` or `/clear` is passed on as text, never carried out. Works with either front desk.
- **A dialog quoted in the conversation is not answered.** Approval and safeguards dialogs count only while the message box is hidden, so an assistant showing such text no longer holds up its person's messages or gets keys pressed.
- **An access file that can't be read for a moment no longer unpairs everyone.** The router leaves the messages at Telegram and tries again; `assistant pair`, `assistant invite` and the router change the file under one lock.

Router restart, and `assistant install` for the assistants' rules (each reads them from its next `/clear`).

Smaller fixes from the same review (`fix/review-small-router`):

- A photo that can't be fetched reaches the assistant with its `file_id`, so `tg download` can still get it.
- Photos kept for the assistants (`~/.claude/channels/telegram/inbox`) are deleted after 90 days.
- The control panel no longer runs `claude mcp list` in an isolated person's folder.
- Two of the router's threads writing the same state file no longer lose a write, and a private file is never readable by others while it is written.
- When answering Stay to the safeguards question fails, the worker still looks for an approval dialog (the rest of Hustilin-Y/multi-claude-eco#6).
- Docs: the worktree folder in `docs/development.md`, and what a restore from the backup add-in leaves to set up again.

Router restart.

And in the relay (`fix/review-relay`):

- Without `RELAY_TOKEN` set (the seconds before a first deploy sets it), the relay takes nobody for the VM. It used to accept `Bearer undefined`.
- Limits a minute on what anyone can send, 429 past them: 120 taps of a person on the bot, 5 of anyone else on Telegram, 60 requests from one address for Siri and Reminders, 120 for OwnTracks.

`assistant relay deploy`.

And messages that got lost, or held everyone up (`fix/review-lost-messages`):

- Messages waiting to be typed in (the assistant asleep, a dialog open, a `/clear` before them) survive a restart of the router, in `state/queue/`. Telegram and the relay are told a message was taken only once the router has routed it.
- After over an hour down the router still doesn't deliver old messages late, but it takes those of the last hour and tells each person which ones didn't reach them.
- A slow Telegram no longer stops the whole router when a message comes from the Mini App's chat or Siri.
- An answer held while Telegram was out of reach shows up in the Mini App's chat once it goes out.

Router restart.

## 2026-12-22

- **The assistants' rules no longer promise full sudo** (`own/rules-sudo-rights`). They said "passwordless sudo" on every machine, also on one where the bot's user may run only a few commands. Now they point to `sudo -n -l` and say not to work around what it leaves out. `assistant install` for the assistants' rules, no restart; each assistant reads them from its next `/clear`.
- **`/resume` lists past conversations and goes back to one** (`own/resume-sessions`, Hustilin-Y/multi-claude-eco#8). Up to 40 of the person's own conversations, 8 a page, newest first, each with its last activity and first message; a tap makes the router type Claude Code's own `/resume <id>` into their session. The one left stays in the list; messages deleted from the chat don't come back. While the assistant is busy it waits like `/clear`, with a Cancel button. Router restart, and `assistant install` for the assistants' rules.

## 2026-12-15

- **Development rules for this fork** (`own/dev-rules`): `docs/development.md` holds the branch model, tests, what needs the owner's OK and the several-sessions rules for development sessions, kept out of the root `CLAUDE.md` (the front-desk prompt). Documentation only: no restart.
- **Shared rules v2 in `docs/development.md`** (`own/dev-rules`): worker sessions push their own branch, a five-line card before the owner's OK for releases and deploys, a fresh-context review before a release, one folder for hand-made worktrees, and the project map refreshed at release. Documentation only: no restart.

## 2026-12-14

- **Claude Code's "resume from summary or in full?" question is answered by the router** (`fix/resume-session-prompt`). Woken for a message after 30 idle minutes, an assistant whose conversation was old and large (1h 29m, 336.5k tokens) came up behind Claude Code 2.1.346's question "Resume from summary (instant, recommended) / Resume full session as-is / Don't ask again". The message box never showed, so the message waited, and the person only heard that something on the screen was in the way. The worker now answers it while the assistant wakes and while work waits in its queue (after an update restart or a crash too), with `"resume_old_session"` from `config.json`: `"summary"` (the default) or `"full"`, and logs the question and the answer. Router restart only, and the setting is read at each answer.

## 2026-12-09

- **A sleeping assistant is woken even when its turn looks busy** (`fix/dialog-check-without-pane`). The worker read dialogs off the pane whenever the turn looked busy, and a transcript written by something else in the assistant's folder (a `claude -p` run there) made a sleeping one look busy: every pass failed on the missing pane before the wake, so its queued message waited. The dialog check now skips a sleeping assistant. Router restart only.

## 2026-12-02

- **A chat request reaches only the add-in it names** (`up/chat-addin`, Hustilin-Y/multi-claude-eco#5). A tab request, a form assist, a message to a model or a Stop used to run the hook of every add-in offering it, so two add-ins with the same action or model id both acted. Router restart only.
- **Data answers for tab requests** (`up/chat-addin`, Hustilin-Y/multi-claude-eco#4). An add-in's `chat_tab_action` may return `{"text", "data"}` and the tab's `api.request` resolves to `{text, data}`, up to 256 KB per answer ("answer too large" over it, "answer not JSON" for data that isn't JSON). Tab requests run up to 4 at once per person ("too many requests" past that), form assists stay one at a time. A page opening later gets no old data. Deployed with `assistant relay deploy` before the router restart.

## 2026-11-29

- **The control panel speaks English, Russian and Ukrainian** (`up/miniapp-languages`, korsicheg/multiclaude#9). It starts in Telegram's language and switches from Profile (RU / UA / EN), kept as `language` in `users.json`.
- **The chat add-in, as offered upstream** (`up/chat-addin`, korsicheg/multiclaude#10), in place of `own/chat-addin`. Its chat screen is now off unless `config.json` has `"chat": {"screen": true}`: with it off, the Mini App shows the panel and other add-ins' tabs (Print) only, the menu button stays Panel, and no message from the page reaches the assistant. Tabs follow the panel's language (`api.lang`, `api.onLang`, a title per language).
- **service-notify follow-ups** (`up/service-notify-followups` and `up/service-notify-teardown`, korsicheg/multiclaude#11 and #12): message ids kept per chat (`to` on edit and delete), backoff and fresh question files for take-offs Telegram refuses, dedupe as one step, the listener refusing other hosts and chunked bodies, `tg edit` refusing service messages, and `assistant addon disable service-notify` staying on while some buttons can't be taken off.
- `up/addon-discovery` and `up/service-notify-press-from-app` merged again as reworded for upstream (korsicheg/multiclaude#7 and #8); their code is unchanged.

To keep the chat screen on this machine, add `"chat": {"screen": true}` to `config.json` before deploying, then `assistant restart`.
