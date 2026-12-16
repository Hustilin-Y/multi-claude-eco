# Service messages

Programs on the machine that aren't Claude sessions ("services", such as a 3D printer's) message the owner on Telegram through the bot, with pictures and buttons, and hear the button presses back, with no assistant in the loop. A tap on a service's button goes straight to that service and never reaches an assistant, so a model can ask the owner to confirm something but can't produce the confirmation itself.

A service calls a small HTTP API on `127.0.0.1` with its own token. It can send a message (Markdown, up to 10 files, pictures shown below the text, inline buttons), edit or delete one it sent, and long-poll for the presses on its buttons. The API runs inside the router, so it costs no new process, and nothing it does spends a Claude turn.

## What it needs

Nothing beyond the bot. Services run on the same machine, under the same Linux user (systemd), since the API listens on the loopback only.

## Setup

1. `assistant addon enable service-notify`. The router restarts and listens on `127.0.0.1:8790`. Another port: `"service_notify": {"port": 8791}` in `config.json`, then restart the router: `sudo systemctl restart assistant-watcher`.
2. `assistant service key <service>` prints that service's token once (a name of a-z, 0-9 and -, up to 32). Put it in the service's own environment file, readable only by you (mode 600). A service has one token: `key` refuses a name that has one, and `assistant service key <service> --replace` makes a new one, after which the old one stops working. `assistant service revoke <service>` forgets it, `assistant service list` names the services with one. Only its SHA-256 is kept, in `state/service-keys.json`.
3. Messages go to the owner. To let a service message someone else in `users.json`, list them in `config.json`: `"service_notify": {"services": {"printer": {"to": ["bob"]}}}`.

Turning it off (`assistant addon disable service-notify`) first takes the buttons off every service message whose buttons still work. If some can't be taken off for now (Telegram out of reach), it stays on and says so: try again later. Buttons in a chat Telegram won't let it edit any more (the person blocked the bot, the chat is gone) count as taken off.

## How far a button can be trusted

The button stops a model from deciding the owner meant yes: the press never passes through an assistant, the service's button ids never reach Telegram or any transcript, and the router checks the press against the message it kept, its chat and its expiry.

It doesn't stop an assistant set on forging one. Assistants are full admins under the same Linux user, so one could:

- read a service's token from the service's settings, and call the API as the service;
- write a press into `state/service-notify/<service>/presses.jsonl`, or change a kept message's service or buttons in `state/asks/`;
- write a tap into the front desk session's transcript, which each tap reaches first and the router reads it from (unless the router polls Telegram itself);
- use the bot's own token (in the Telegram plugin's `.env`) to relabel a message's buttons, so the owner taps what reads "Cancel" and the service gets "Print";
- run `assistant service key <service> --replace` and take the service's presses for itself. The assistants' rules forbid them that command, and `key` never replaces a token silently.

Closing all of that would need the router and the services to run as users the assistants aren't.

The API is a TCP port on the loopback, so it's for a machine whose only users are the bot's: another local Linux user could take the port while the router restarts and see a service's token, or answer its long-poll. Services keep their token readable only by themselves (mode 600), and the Python client never goes through a proxy.

## The API

Every request carries `Authorization: Bearer <token>`; the service is whoever the token belongs to. Bodies are JSON, at most 20 MB, and the router takes 2 sends at a time: the next waits up to 30 seconds for its turn, then is 429. Answers are JSON; an error is `{"error", "detail"?, "retry_after"?}`.

| Request | Body | Answer |
| --- | --- | --- |
| `POST /v1/messages` | `text` (Markdown, required), `buttons`, `files`, `to`, `silent`, `dedupe`, `expires_in`, `once` | `{"message_id"}`, or `{"message_id", "duplicate": true}` |
| `PATCH /v1/messages/<id>` | `text`, `buttons`, `expires_in`, `once`, `to` (each optional) | `{"message_id"}` |
| `DELETE /v1/messages/<id>?to=<name>` (`to` optional) | | `{"message_id"}` |
| `GET /v1/presses?wait=<s>` | | `{"presses": [{"seq", "message_id", "button_id", "label", "by", "at", "via"}]}` |
| `GET /v1/health` | | `{"ok": true, "telegram": "reachable" or "unreachable"}` |

- `buttons`: rows of `{"id", "text"}`, at most 8 a row and 24 in all. `id` (up to 128 characters, unique in the message) is the service's own: it comes back in a press and never leaves the machine. `text` is the label, up to 64 characters.
- `files`: up to 10 `{"name", "data"}`, `data` in base64, each `name` a plain file name with no control characters, which the file keeps on Telegram. `.jpg`, `.jpeg`, `.png` and `.webp` show as pictures below the text, anything else as a file.
- `to`: a name in `users.json` the owner allowed for this service (403 otherwise); the owner when left out.
- `silent`: no notification sound. Quiet hours, when that add-in is on, apply anyway.
- `dedupe`: a key of up to 128 characters. Sending the same key again within 7 days sends nothing and answers the first message's id with `"duplicate": true`, so an event sent again after the service restarted shows once. It's kept as soon as the message is out, before its buttons go on, so a send tried again after any error shows once too.
- A message with buttons goes out without them and gets them a moment later, once the router has kept it, so no button of a service's is ever on Telegram without the record that says its taps are the service's. When Telegram asks to wait a few seconds (up to 5) first, the router waits within the call. If they still can't be put on, the answer is 502 `buttons_failed` with the message's id as `message_id`: the message went out, so don't send it again; put the buttons on with an edit, or let it be. If Telegram put them on after all, they come off at their expiry.
- `expires_in`: how many seconds the buttons work, 24 hours unless given, 7 days at most. Then the router takes them off by itself and adds "⌛ Expired: nothing was done." to the message ("⌛ Expired." for buttons that stay, which may have been pressed before), and a tap that races it does the same. A press still waiting on expired buttons is dropped. A take-off Telegram refuses is tried again after 10 seconds, then twice as long each time, up to an hour.
- `once` (true unless given): the first tap takes the buttons off and shows "⏳ <label>…" under the text, so a second tap can't happen; the service then edits the message to say what it did. With `false` the buttons stay and every tap is a press (for something like "📷 Snapshot now").
- Telegram numbers messages per chat, so a service that messages two people may have a message of the same id in each: then an edit or a delete names whose with `to` (409 `ambiguous` otherwise; 403 for someone the service may not message). A press's `by` is the person whose chat it was made in, so `to=press["by"]` always names the right one.
- An edit changes only what it names. `buttons: []` takes them off; new buttons make the message pressable again, for `expires_in` or another 24 hours. Pictures stay. Only the service's own messages can be edited or deleted (404 otherwise), for 30 days; Telegram lets a bot delete one for 48 hours.
- Presses: `GET /v1/presses?wait=25` answers at once with what's waiting, or holds up to `wait` seconds (25 at most) for the next one. A press is handed over once, and leaves the queue as it's answered; a long-poll whose caller hung up meanwhile (the service restarted) leaves it for the next one. One the service doesn't take within 2 minutes is never handed over: it's dropped, and the message edited to "⚠️ <service> didn't pick this up in time: nothing was done.", so a press the owner was told did nothing never reaches the service later. If the service dies right after taking a press, that press is lost and the message stays at "⏳ …": for a confirmation, the safe way to fail. A press the router can't queue (a full disk) never reaches the service: the message says "⚠️ This couldn't be passed on to <service>: nothing was done.", and buttons that stay are kept. At most 4 long-polls at once per service.
- `via` says where a press was made: `telegram` for a tap, `miniapp` for a press another router add-in made for the person whose Mini App page asked, through `taps.press_from_app(user, service, message_id, index, now)`. That runs the same checks as a tap under the same message lock (that service's message, in that person's chat, the button exists, not answered when `once`, not expired), queues the press, wakes the service and shows "⏳ <label>… (Mini App)" on the message. The page sees labels and positions only: button ids never leave the router. A tap after a press from the app, or the reverse, is "already answered".
- Errors: 400 `bad_request` (with a `detail`), 401 `unauthorized`, 403 `recipient_not_allowed`, 404 `not_found`, 409 `ambiguous`, 411 `length_required` (a chunked body), 421 `wrong_host` (a request for a host other than 127.0.0.1, localhost or [::1]), 413 `too_large`, 429 `rate_limited` (with `retry_after`), 500 `not_kept` (the message went out, its id as `message_id`, but its buttons couldn't be kept, so they were never put on; a send with its dedupe key gets that message), 502 `buttons_failed` (the message went out without its buttons, its id as `message_id`), 502 `telegram_refused` (Telegram's reason as `detail`), 503 `telegram_unreachable`. A message is never held while Telegram can't be reached: the service decides whether to send it again.
- Limits per service: 20 new messages a minute, 60 edits and deletes a minute (checked before the body is read), on top of Telegram's own. For every service together: 16 connections at once, each dropped after 10 seconds of sending nothing, and 2 sends at once.
- The router's log has one line per request, except health checks and long-polls that brought nothing: the service, the method and path, the status, how long it took, and for a message the text's length and the number of files. Never a token, a text, a button id or a file.
- The router's restart takes the API away for a few seconds; the presses waiting are kept on disk.

## A Python client

[client/multiclaude_service.py](client/multiclaude_service.py) is one file, standard library only: copy it into the service. It tries a failed connection again (1, 2, 4… seconds, 5 times), waits once on a 429, and raises `ServiceError` (`status`, `code`, `detail`, `retry_after`, and `message_id` for `buttons_failed`) for anything else. Every send carries a dedupe key, its own when you give none, so one it tries again never shows twice.

```python
from multiclaude_service import Service

svc = Service("http://127.0.0.1:8790", os.environ["MULTICLAUDE_TOKEN"])

mid = svc.send("🖨️ **Plate 1** ready: 2 h 14 m, 38 g PLA", files=["preview.png"],
               buttons=[[("print:7f3a", "Print plate 1"), ("cancel:7f3a", "Cancel")]],
               expires_in=600, dedupe="confirm:job42")

for press in svc.presses():  # long-polls forever; each press comes once
    if press["button_id"] == "print:7f3a":
        svc.edit(press["message_id"], "✅ Printing plate 1", to=press["by"])
    elif press["button_id"] == "cancel:7f3a":
        svc.edit(press["message_id"], "✖️ Cancelled", to=press["by"])
```

A confirmation's button id can carry the service's own token for it (as `print:7f3a` above), which the service checks when the press comes: still unexpired, not used yet, the job unchanged. The router's expiry and single press are a second line, not the only one.

## Files

- `lib/multiclaude/addons/service_notify/`: `__init__.py` (the hooks), `api.py` (the HTTP API), `messages.py` (checking, sending, editing, deleting, keeping a message with buttons), `taps.py` (presses, expiry, presses not taken), `store.py` (what's kept on disk).
- `addons/service-notify/`: `assistant-service` (the command), `teardown`, `next-steps`, `rules.md`, `client/multiclaude_service.py`.
- State: `state/service-keys.json` (token hashes), `state/service-notify/live.json` (messages whose buttons still work), `state/service-notify/<service>/` (`presses.jsonl` and `seq`, `sent.json` for 30 days, `dedupe.json` for 7), and each message with buttons kept as a question of kind `service` in `state/asks/<chat>/<message id>.json`.

## Checking it works

1. After `assistant addon enable service-notify` the router's log says `service-notify: listening on 127.0.0.1 port 8790`.
2. Put `Authorization: Bearer <token>` in a file only you can read, so the token isn't in a command line, and ask for the health: `curl -s -H @auth.txt http://127.0.0.1:8790/v1/health` answers `{"ok": true, "telegram": "reachable"}`.
3. Send one message with a picture and a button, edit it, and check the picture stays: the Bot API doesn't say whether an edit keeps a rich message's pictures, so the add-in sends them again by the file ids Telegram gave. If the router's log says `Telegram gave no file ids`, edits drop pictures on this Bot API version.
