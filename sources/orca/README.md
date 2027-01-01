# The Orca connector

Reads the items of every Orca bot on this computer and sends them to the [gateway](../../docs/gateway.md), and brings the owner's
messages back to them. Python only, nothing from `connectors/`. Settings: [config.example.toml](config.example.toml).

```bash
python3 connector --config connectors-orca.toml          # one run; start it every 5 minutes
python3 connector --config connectors-orca.toml --warm   # read everything, send nothing: once, right before the switch
```

- **One connector, all bots.** It finds them in `bots_dir`. When one can't be read, the run is partly good and nothing at all is closed in
  it, for an item that is missing may have gone to that bot.
- **Ids.** An item's number stays when the item changes hands, so it is the id: `103`, and `103/ctx_ab` for a worker's run. People go on
  seeing `helper#103` (`shown_as`).
- **Signs of life.** While an agent works, one goes out every 20 minutes, and its last one when it stops. The board calls an agent quiet
  after an hour.
- **Messages.** Each goes to the chat that owns the item (`orchestration send --from bot:<id> --to bot:<id> --item <n> --type handoff`), as one request
  with an id worked out from the command's. Orca takes no message without a sender, and a job runs in no chat, so the item's own bot is the sender. Orca
  keeps requests: `request-show` says whether one was carried out, and the same id again is not carried out twice. The connector asks before it sends, and
  again when a send was not confirmed. What Orca can't say stays `unsure`, and a later run asks first. One that Orca still calls `pending` after the hold
  was cut off in Orca itself, so the same request goes again. An item that is done takes a message, for its bot opens it again. One that is canceled does not.
- **Replies.** The message asks the bot for a comment on the item that ends with the message's mark. A comment without the mark, or a moved item, counts
  only after half an hour, for it may be about other work. A moved item never answers an Ask to validate.
- **Nothing is closed on a guess.** An item that was there in the last run and is in no list now is asked for by its number: only what Orca no longer has, or
  gave to a bot of another computer, is closed.
- **Merge and Close** are messages too: the bot that has the work is asked, as today. Orca itself merges nothing.
- **Memory.** One file holds how far each item was read. If it is lost, everything is read again and the board keeps each line once.

## What is assumed of Orca's command line

`kit/fake_orca.py` is all of it in one place.

| Command | What is used | From |
| --- | --- | --- |
| `<bots_dir>/<folder>/bot.json` | `id`, `name` | the owner's own script |
| `bot item list --bot <name> --all --json --limit 100 [--cursor]` | `items[]`, `nextCursor`; the newest change first, so the front is read again when there are several pages | the old connector; the order from Orca's help |
| `bot item show <n> --json [--after e<n>]` | `events[]`, `nextCursor`; of an event `id`, `kind`, `at`, `actor.kind`, `actor.chatId`, `data.text`, `data.ask`, `data.answers` | the old connector |
| `orchestration worker-show`, `repo list`, `automations list` | as the old connector | the old connector |
| `bot list --json` | `bots[].name`; only asked when a bot's folder is gone. It names bots of other computers too | Orca's help |
| `orchestration send ...` with the options in `cli.py`, `SAY` | the message goes to the chat that owns the item, also of one that is done; nothing of it stands on the item | tried |
| `orchestration request-show --request <id> --json` | `state`: `completed`, `pending` or `absent`; also without a sender | tried; `pending` from Orca's help |
| a move of an item | an event `status` with `data.from` and `data.to` | tried |
| an error | `{"ok": false, "error": {"code": "..."}}`; `not_found` means that it is not there | tried |

"Tried" means on a real Orca, on 1 January 2027, with one test item. There `bot item show <n>` also worked for the item of any bot, and a message without
`--from` was refused with `no_active_sender_terminal`.
