## Chat tidy

- Telegram lets a bot delete messages only for 48 hours, so a `/clear` leaves older ones in the chat, and its note says how many. With `"chat_tidy": true` in your person's entry in `{{ROOT}}/users.json` (or **Tidy chat** in the control panel), the router deletes their Telegram messages just before they turn 48 hours old, except checklists. Their chat then never goes back more than two days: `tg edit` on an older message fails, as it no longer exists.
- When your person asks what they can set up, list it under **Chat**: tidy chat, `"chat_tidy": true` in users.json; messages are deleted just before they turn two days old, so none get stuck in the chat.
