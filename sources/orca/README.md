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
- **Messages.** Each becomes one comment of the owner on the item, with the mark `[loopboard <id>]` at its end. The connector looks for
  that mark before it sends and after. A message that was sent but not confirmed is looked up by a later run, never sent again blind.
  An item that is done takes a message, for its bot opens it again. One that is canceled does not.
- **Merge and Close** are messages too: the bot that has the work is asked, as today. Orca itself merges nothing.
- **Memory.** One file holds how far each item was read. If it is lost, everything is read again and the board keeps each line once.

## What is assumed of Orca's command line

Taken from the old connector and its recorded answers (`connectors/tests/fixtures/orca`), unless marked **new**. `kit/fake_orca.py` is all of it
in one place.

| Command | What is read |
| --- | --- |
| `<bots_dir>/<folder>/bot.json` | `id`, `name` |
| `bot list --json` | `bots[].name`. **New:** it names exactly the bots that have a folder; another name makes the listing incomplete |
| `bot item list --bot <name> --all --json --limit 100 [--cursor]` | `items[]`, `nextCursor`; of an item `number`, `title`, `description`, `doneMeans`, `status`, `question`, `wait.text`, `links[]`, `chat.id`, `owner.name`, `lastActivityAt`, `updatedAt`, `createdAt`, `closedAt`. **New:** `--all` names items closed long ago too, and a number is never used for two items |
| `bot item show <n> --json [--after e<n>]` | `events[]`, `nextCursor`; of an event `id`, `kind`, `at`, `actor.kind`, `actor.chatId`, `data.text`, `data.ask`, `data.answers`. **New:** it works for the item of any bot without `--bot`; a move is an event of kind `status` with `data.to` |
| `orchestration worker-show --dispatch <ref> --json` | `liveness`, `activity`, `lastActivity`, `workspace` |
| `repo list --json`, `automations list --json` | as today |
| **New:** `bot item comment <n> --as-owner --body-file <file> --json` | puts the owner's message on the item and **wakes its bot**, also when the item is done. It answers `{"ok": true}` once the comment is there, and the comment is an event `commented` whose `data.text` is the text, unchanged. The words of this command are the setting `say` |
| Errors | `{"ok": false, "error": {"code": "..."}}`, and a code that ends in `not_found` for what is not there |
