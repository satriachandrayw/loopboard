# Contract test kit

Says whether a connector or a gateway follows the [connector contract](../docs/contract.md). It talks HTTP and starts commands,
so what you test can be written in any language.

You need [uv](https://docs.astral.sh/uv/) and a copy of this repository. Run it from the repository's folder:

```sh
uv run --project contract-kit contract-kit connector --help
```

Each check prints one line, `ok`, `FAIL` or `skip`. A failed check says what went wrong and which rule it stands for. The last
line says `PASSED` or `FAILED`, and the exit code is 0 only when it passed. To run a few checks again, add
`--only first-run one-change`.

## Test a connector

The kit plays the gateway. Your connector runs against a **test source**: a small stand-in for the real source, whose records
the kit can change. A file is enough.

You write one more program, the **adapter**. The kit calls it to change the test source and to start your connector.

```sh
uv run --project contract-kit contract-kit connector --adapter "python3 my_adapter.py" --declaration connector.json
```

- `--declaration` is the JSON file from [Adding a source](../docs/contract.md#address-key-and-requests). It decides which command
  checks apply.
- The kit starts `python3 my_adapter.py <step>` in the folder you are in, so give a path that works from
  there. It runs one step at a time, each as a new process.

Every step gets three environment variables:

| Variable | Holds |
| --- | --- |
| `LOOPBOARD_ADDRESS` | the gateway's address |
| `LOOPBOARD_KEY` | the key |
| `KIT_DIR` | an empty folder for this check. Keep the test source and anything your connector remembers in it |

Your adapter hands the address and the key to the connector in whatever way the connector takes its settings.

### The steps

| Step | What the adapter does | What it prints |
| --- | --- | --- |
| `reset <n>` | makes a new test source with n open records that can be read, and forgets everything else | `{"open": ["1", "2"]}`, the n record ids as your connector sends them |
| `add` | adds one open record | `{"id": "3"}` |
| `change <id>` | changes something in the record that your connector sends, such as the title. Every call makes a new change | |
| `finish <id>` | finishes the record. It stays at the source | |
| `remove <id>` | deletes the record from the source | |
| `break <id>` | makes the record unreadable. It is still there, and your connector can still tell its id | |
| `mend <id>` | makes it readable again | |
| `down` | makes the whole source fail when it is read | |
| `up` | ends that | |
| `delivered <command id>` | counts how many times this command was carried out at the destination | `{"times": 0}` |
| `run` | one run of your connector, with commands and report | |
| `run listing` | the same, for a run in which the hourly listing is due. If your connector sends one in every run, treat both alike | |

- A step that prints something prints one JSON object as its last line. The others may print nothing, or `{}`.
- Every step but `run` must end with exit code 0. The exit code of `run` does not count, because a failed run may use it.
- `run` must end within three minutes and any other step within one minute.
- Write what goes wrong to stderr. The kit shows the end of it when a check fails.
- The **destination** is where your connector brings commands. In a test, write each carried-out command's id to a file.
- `break` must do what a real bad record does, for example leave out a field your connector needs. Do not let the connector look
  for a mark made for the test.

### What it checks

The checks give a `note`, or another command that needs only a record and a text (`send_back`, `revise`, `validate`, `cancel`).
A connector that declares none of these skips them.
The check `hold-is-over` is only for a connector that declares `"can_look_up": false`. An `answer`, a `merge` and a `close` are not checked.

After every run the kit also checks that:

- every message is in the format and has no field the contract does not know;
- no message id is used for two messages, and none of an earlier run is used again;
- a record's version never goes down, and its fingerprint changes exactly when its content does (the connector itself stays the
  same during the test);
- requests do not overlap, and the report is the last message;
- the `User-Agent` names the connector.

The kit's gateway adds a field you do not know (`x_later`) to every answer. That is on purpose.

To try your connector by hand, start `contract-kit standin`. It prints an address and keys.

[`example/`](example/) holds a made-up connector for a library desk, with its adapter. It keeps nothing between runs. Try it:

```sh
uv run --project contract-kit contract-kit connector \
  --adapter "python3 contract-kit/example/adapter.py" --declaration contract-kit/example/connector.json
```

## Test a gateway

The kit plays two connectors, `main` and `other`.

```sh
uv run --project contract-kit contract-kit gateway \
  --address http://localhost:8800 --test-address http://localhost:8800/kit \
  --key KEY-OF-MAIN --second-key ANOTHER-KEY-OF-MAIN --other-key KEY-OF-OTHER
```

The gateway must take three more requests, all `POST` with a JSON body and all answered with 200 and a JSON object. They let the
kit start clean, give a command as the board would, and move the clock. **Never switch them on where real messages arrive:** the
first one deletes everything.

| Path after the test address | Body | What the gateway does |
| --- | --- | --- |
| `/reset` | `{"connectors": {"main": <declaration>, "other": <declaration>}}` | forgets all messages, records, listings and commands of both, sets the clock back to normal, and uses these declarations |
| `/clock` | `{"advance_seconds": 300}` | from now on, reads the time that much later. It adds up |
| `/command` | `{"connector": "main", "command": {"kind": "note", "record": "a", "text": "..."}}` | puts the command in the line and answers with it, `id` included. `at` is now and `expires_at` 24 hours later |

Time that passes must have its effect at the next request, without waiting for a timer.

What a gateway stored cannot be seen from outside. The kit sees it in the answer to a listing: `send` names every record that the
gateway does not have in that form. So this kit cannot see what the board shows, what became of a record's fields, or whether a
message survives a restart. Test those in the gateway itself. This repository's own gateway does: `scripts/acceptance-gateway.sh`.

## Work on the kit

```sh
cd contract-kit && uv run pytest -q
```

- `docs/contract.schema.json` is the one source of the field tables in `docs/contract.md`. After a change to it, run
  `uv run python -m contract_kit.tables --write`.
- `standin.py` follows every rule in memory. Each rule can be switched off, and a test shows that the kit then fails the right
  check. `tests/toy.py` does the same for connectors. A new rule needs its check and its fault.
