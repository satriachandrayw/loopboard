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
- **Messages.** Each goes to the chat that owns the item (`orchestration send --to bot:<id> --item <n> --type handoff`), as one request with an id worked
  out from the command's. Orca keeps requests: `request-show` says whether one was carried out, and the same id again is not carried out twice. The
  connector asks before it sends, and again when a send was not confirmed. What Orca can't say stays `unsure`, and a later run asks first.
  An item that is done takes a message, for its bot opens it again. One that is canceled does not. The first comment of the bot on the item after it is the reply.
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
| `orchestration send ...` with the options in `cli.py`, `SAY` | each option is in Orca's help | Orca's help |
| `orchestration request-show --request <id> --json` | `completed`, `pending` or `absent` | Orca's help |

**Not confirmed yet, so try it with one test item:**

1. `send` works from a job that is no chat of a bot, without `--from`.
2. `--retry-request` takes an id Orca has not seen before (here a UUID), and carries it out the first time.
3. Where the answer of `request-show --json` has its word: a field `status`, `state` or `outcome`, at any depth.
4. `--item <n>` reaches the chat of an item that is done, and `handoff` wakes its bot.
5. `bot item show <n>` works for an item of any bot; a move of an item is an event of kind `status` with `data.to`.
6. An error is `{"ok": false, "error": {"code": "..."}}`, and a code that ends in `not_found` means that it is not there.

If 1, 2 or 4 is not so, `say` in the settings says the command in other words, with `{bot}`, `{number}`, `{subject}`, `{file}` and `{request}`.
