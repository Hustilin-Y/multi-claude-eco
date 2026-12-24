# Chat tidy

Telegram lets a bot delete a message only while it's less than 48 hours old, so a `/clear` that comes later than that leaves the older messages in the chat for good; its note says how many stayed. With this add-in, a person can have the router delete their Telegram messages just before they turn 48 hours old, so their chat never goes back more than two days and nothing gets stuck in it.

Their checklists (`tg checklist`) stay, as one may be in use for days, and so do messages still on their way to the assistant. When nothing younger is left, a quiet "🧹 Messages over two days old are tidied away." goes out first, since a chat with a bot that stands empty shows Telegram's big Start button; in a chat nobody writes in, that note comes again every two days. Slack has no such limit and is left alone.

## What it needs

Nothing beyond the core.

## Setup

1. `assistant addon enable chat-tidy`. It takes effect at once.
2. A person turns it on with `"chat_tidy": true` in their `users.json` entry, or with **Tidy chat** in the control panel (`/config`), which shows it while this add-in is on. Their assistant can set it for them too.

## Files

- `lib/multiclaude/addons/chat_tidy.py`: the check every 10 minutes, the note and the control panel's setting.
