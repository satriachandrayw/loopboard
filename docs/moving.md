# Moving a source to the gateway

A source moves from its old script to a connector that speaks the [contract](contract.md) and sends to the
[gateway](gateway.md). Four tools do that, the same for every source:

| | What it does |
| --- | --- |
| `sources/<name>/connector/` | the connector. It needs nothing but Python, and imports nothing from `connectors/` |
| `sources/install.py <name>` | installs the committed version in a folder of its own. `--back` puts the one before back in use |
| `moving/compare.py` | runs the old script and the connector side by side on this computer and says how the two boards differ |
| `moving/move.py` | the switch, and the way back |

All of them read one settings file per source: `moving/settings.example.toml` shows it.

## Compare

```bash
cd moving
uv run --python 3.13 python compare.py tick  --settings <file>   # one comparison. Start it every 15 minutes
uv run --python 3.13 python compare.py now   --settings <file>   # the last one, record by record
uv run --python 3.13 python compare.py prove --settings <file>   # plants one difference of each sort. Each must be found
```

Nothing of it is sent anywhere. It copies the source's input once, gives both sides that copy, and lets each send to a private
board. Those boards and the gateway between them run the real code, on database files under `state`. The live board is only read,
to be sure that the private board of the old script shows what people see.

A difference has a sort (record, status, who it waits on, task, link or text) and a cause. The comparison knows these causes by itself:

- the connector could not read the record, so the board keeps what it had;
- the gateway holds a listing that would close too much;
- a project has no page: the old script keeps an empty line, the connector none, and the project page says the same;
- the live board is one run behind.

Any other difference has no cause yet, and the day is not good. Find it, and either mend the connector or write the cause into
`explained` in the settings.

`tick` prints one line a day, for `days` days, and then does nothing any more. A day is good when at least 90% of its comparisons ran and no
difference was without a cause. No line for more than a day means that the job itself does not run.

A source whose case file (`moving/cases/<name>.py`) has `seed` starts both private boards with the live one's records, so the connector has to go on with
them as on the day of the switch. `cause` names what else may differ, and why. A command line is asked once and both sides get that answer
(`cases/recorded.py`), which passes on reads only.

**What it can't show:** the network, the real key, and Cloudflare's own database. `scripts/practice-move.sh` covers the last on local
Workers, and the switch checks the real thing before it stays.

## Switch, and back

```bash
uv run --python 3.13 python move.py switch --settings <file>
uv run --python 3.13 python move.py back   --settings <file>
uv run --python 3.13 python move.py status --settings <file>
```

One file, the flag, says who is in charge. The job that runs the source looks at it under a lock, and `move.py` holds that lock from
start to end. So the two never run at the same time.

**Switch:** the old script runs a last time. The gateway forgets the fingerprints it had, so that it asks for every record. The flag is
turned and the connector runs. Then the board is compared with itself before the switch. It starts only after all days of the comparison were good. To compare again from the
start, delete the folder `state`. It stays only if the run was good, every
record is the same, and every record now belongs to the connector. Else, or if anything breaks on the way, it goes back by itself and says why.

For a source that changes all day (`busy = true` in the settings) a record on which something happened between the two runs may differ, and the last line says
how many did. `warm` is a command that lets the connector read its source without sending, so that its first real run is short. With `queue`, the name of
the board's own queue for the source, the switch waits until nothing of the owner's is left in it. A record that neither side sends any more, closed
long ago, stays as it is.

**Back:** the source is closed at the gateway, so nothing new comes in. What is on its way gets 90 seconds to arrive. What is left, or was
set aside, is dropped. Only then the flag is turned and the old script runs. Dropping loses nothing, because the old script sends all its
records on every run (Orca's does, with closed ones for 30 days and their newest lines; an older line that was dropped is read again, for its own memory did not
move on meanwhile). For a source whose old script does not, this step needs another answer first.

`back` refuses while a command (an answer or a note) is still on its way to the source, or the board has not heard what became of one.
Closed at that moment, the connector could not report it any more.

If `move.py` is stopped halfway, start `back`. It can be started at any point. Until then, one of two things is true: the one in charge
still runs, or the source is closed at the gateway and every run fails with an error.

The source keeps its name, so its row on the Sources page and its history go on. It can't read quiet because of the move: that takes 45
minutes without a good run, and either way takes a few minutes. During the way back it reads "Switched off" for a moment.

`bash scripts/practice-move.sh` practises both ways on local Workers with a made-up wiki, and then with a made-up Orca: three bots, messages on their way, and a
gateway, a board and an Orca that stop in between. Each must print `PRACTICE PASS`. `practice-move.sh orca` runs one.

## The next source

It needs a folder in `sources/`, a file in `moving/cases/` with `freeze`, `old` and `new`, and a settings file. `talk.py` can be copied as it is: from
`sources/wiki/`, or from `sources/orca/` with `commands.py` for a source that takes commands. Send `last_activity_at` with every record: without it, the switch itself counts as new activity. Its ids must stay when a record
moves at the source; send the name people see in `shown_as`.
