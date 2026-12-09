# Changelog

What changed on `live`, the fork's deploy branch: korsicheg/multiclaude's `main` plus the topic branches merged into it. Newest first.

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
