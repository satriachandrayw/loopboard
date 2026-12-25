# Connector contract, version 1

What a connector and Loopboard say to each other, as JSON over HTTPS. The contract names no product: a connector for any
source can be written from this page. Loopboard knows which source is speaking from the key, never from the message.

Version 1 has one message so far, `run.report`. The records themselves still go to
[`POST /api/ingest`](api.md#post-apiingest).

## Sending

`POST /api/ingest/messages` with the connector's own key (`Authorization: Bearer <key>`), one message per request:

```json
{"contract": 1, "id": "5f0c1d6e2b7a4c39", "type": "run.report", "run": {"outcome": "good", "records": 42, "every_minutes": 5}}
```

| Field | Meaning |
| --- | --- |
| `contract` | `1` |
| `id` | this message's own id, 1 to 64 characters; the same one when the same message is sent again |
| `type` | `run.report` |
| `run` | the report, below |

- A field Loopboard does not know is ignored, so a newer connector works with an older board.
- A change that would break an old connector becomes version 2; `contract` says which one a message uses.
- Status codes: 200 `{"accepted": true}`, 401 unknown key, 403 the key belongs to no source, 422 the message is not in
  this format.

## `run.report`

Send one after **every** run, also a run with nothing new, and also one that failed before it could read anything.

| Field | Meaning |
| --- | --- |
| `outcome` | `good`, `partly_good`, `failed` or `off` |
| `records` | how many records the run read and Loopboard accepted |
| `unchanged` | `true` when the source had not changed, so nothing was read or sent. What the last run skipped still counts as skipped |
| `skipped` | the records left out, each `{"id", "reason"}` (1 to 200 characters each), at most the first 50 |
| `skipped_total` | how many were left out in all |
| `reason` | why a `failed` run failed, one line of at most 200 characters |
| `every_minutes` | how often the connector is scheduled to run (1 to 10080). Without it the board assumes 15 |

| Outcome | When |
| --- | --- |
| `good` | everything the source has was read and accepted |
| `partly_good` | some records were left out, the others arrived. Needs `skipped` or `skipped_total` |
| `failed` | the source could not be read, or Loopboard did not accept the run |
| `off` | switched off on purpose. It stays off until the next report with another outcome |

Never put a secret or a person's text in a reason.

## What a connector must do

1. **One bad record costs only itself.** A record that cannot be read, or that Loopboard refuses, is left out and named in
   `skipped`; the others are sent.
2. **A source that cannot be read at all is a failed run.** So is one in which no record can be read.
3. **A run that left something out never closes records as missing.** A skipped record is not gone.
4. **The report never changes the run.** When the report cannot be sent, the records still count.

## What the board does with it

Per source it keeps the **last report** and the **last good run** (`good` or `partly_good`). When a page is read:

| State | When |
| --- | --- |
| Good | the last good run is within the limit |
| Partly good | the same, and that run left records out |
| Quiet | no good run for three expected runs, and at least 15 minutes |
| Switched off | the last report said `off`, or the source's key was revoked |
| No report yet | it never reported. It is never quiet |

A source that runs every 5 minutes or faster is quiet after 15 minutes, one that runs every 15 minutes after 45.
