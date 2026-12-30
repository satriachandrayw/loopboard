# Shaking the board

`shake/` replays made-up changes in odd and random ways on a local copy, and shows where the board does not end in the right
state. It only finds; it fixes and files nothing. The plan is GitHub issue #87.

```bash
cd shake
uv run --python 3.13 python shake.py run --minutes 30 --seed 1      # random cases until the time is up
uv run --python 3.13 python shake.py run --rounds 200 --seed 1      # or a number of cases
uv run --python 3.13 python shake.py replay sync:366                # one seed again
uv run --python 3.13 python shake.py replay runs/1.json             # every fault of a saved run again
uv run --python 3.13 python shake.py prove                          # does it still find the four known faults?
```

Exit code 0: nothing found. 1: a fault. 2: it could not run, or a case broke the test itself. Take a new seed for each run. It needs uv 0.13.4 or newer
and `npx`, and port 8796 free: one run at a time.

## What a run does

1. A seed gives a case: a few changes at made-up sources (two Orca bots, GitHub issues and pull requests, Kanban cards), and
   between them connector runs that go wrong. The source is down, the run is cut off or killed, the board answers 500, its answer
   gets lost, a batch arrives in parts, an old request arrives again.
2. When all is quiet again, the board is compared with what the sources say, and with the board after the same changes sent once
   and in order.
3. One case in four is about messages: a note, a bump, a validate request and an answer are sent from the board, and the real
   delivery scripts carry them to stand-in agents that are slow, die, or reply twice. Each must arrive once, and the reply once.
   In between the filing reader runs, with a stand-in for each of its models that names a random target of what is offered, and a person takes
   some of its filings back ([design-filing-reader.md](design-filing-reader.md)). Whatever it does, a key, a person's filing, every status and every line must survive.
   About one case in seven ends with a new Orca item whose title has the words of a task that is there already. Its issue arrives, and
   the scheduled pass runs before the item's next sync (GitHub issue #112). Auto-filing must leave such an item alone for 45 minutes.
4. A case that fails is run a second time from the same seed, then cut to the fewest changes that still fail.
5. What is left runs on a real local Worker. Only what fails there too is a fault. The last part of the time goes to new cases
   straight on that Worker.

Most of the time the Worker's own code runs in one process on a database in memory, which is much faster than the real one.
Both use the real connectors and the Worker's own ingest; there is no copy of their rules in `shake/`.

The first run of 30 minutes (seed 870000) did 2,092 cases in process and 51 on the Worker. `shake/first-run.json` holds one case for
each of the six faults it found, cut short: `python shake.py replay first-run.json`. They are fixed (GitHub issues #92 to #96), so
none of them may fail again.

## Known behaviour

`shake/known.py` is the one list of what looks like a fault and is right, each entry with its reason. A finding it explains is
counted in the summary and not reported. Add an entry only for behaviour that a document describes.

## Messages to agents outside this repository

The Paperclip delivery script is in this repository. The script that brings messages to the other agents belongs to the agent host.
To test it as well, name a copy of its folder (with `cos/` and `tests/fake_orca.py`):

```bash
SHAKE_DELIVERY=<folder> uv run --python 3.13 python shake.py run --minutes 30 --seed 1
```

Its calls to real tools and addresses are closed before it runs. Without it only the Paperclip side is tested, and the summary says so.

## Limits it keeps

- It talks to `http://localhost:8796` and refuses every other address. Its database is a new temporary folder, removed at the end.
- It stops the Worker it started, by its own process group.
- Everything that is sent goes through `Stage.send` in `shake/stage.py`. When a source moves to the gateway, that is the place to change.

## When something changes

- A seed gives the same case only with the same version of `shake/`. A saved file holds the steps, so it stays valid.
- `prove` takes one line out of the code for each known fault. When such a line changes, it stops and says which; put the new line
  in `shake/selfproof.py`.
