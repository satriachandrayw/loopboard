-- Decision records (docs/api.md, Decisions). Expand-only: two new tables and a backfill of the open
-- ask tasks; nothing existing is dropped or altered.

CREATE TABLE decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reply_code TEXT NOT NULL,
  project_id INTEGER REFERENCES projects(id),
  task_id INTEGER REFERENCES tasks(id),
  epic_id INTEGER REFERENCES epics(id),
  question TEXT NOT NULL,
  answer_how TEXT,
  options TEXT NOT NULL DEFAULT '[]',
  pick TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN
    ('open','answered','picked_up','done','failed','moot','expired','dropped')),
  answer TEXT,
  answered_by TEXT,
  answered_via TEXT CHECK (answered_via IS NULL OR answered_via IN ('loopboard','telegram')),
  answered_at INTEGER,
  target TEXT NOT NULL DEFAULT 'thread',
  outcome_evidence TEXT,
  link_how TEXT NOT NULL DEFAULT 'none' CHECK (link_how IN
    ('task','text','card_id','pr','tracker_key','project','manual','none')),
  source TEXT NOT NULL,
  external_id TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  status_at INTEGER NOT NULL,
  seq INTEGER NOT NULL DEFAULT 0
);

-- One decision per reply code. If two existing ask tasks share a code, the backfill below fails on
-- this index and the migration aborts with no decision written.
CREATE UNIQUE INDEX decisions_reply_code ON decisions(reply_code);
CREATE INDEX decisions_seq ON decisions(seq);
CREATE INDEX decisions_project_id ON decisions(project_id);
CREATE INDEX decisions_task_id ON decisions(task_id);
CREATE INDEX decisions_epic_id ON decisions(epic_id);

CREATE TABLE decision_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  decision_id INTEGER NOT NULL REFERENCES decisions(id),
  at INTEGER NOT NULL,
  actor TEXT NOT NULL,
  via TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL
);

CREATE INDEX decision_events_decision_id ON decision_events(decision_id);

create trigger decision_events_no_update before update on decision_events
begin
  select raise(abort, 'decision events are append-only');
end;

create trigger decision_events_no_delete before delete on decision_events
begin
  select raise(abort, 'decision events are append-only');
end;

-- Backfill: one open decision per task that carries a reply code and is still open. seq numbers the
-- rows 1..n in task id order.
INSERT INTO decisions(reply_code, project_id, task_id, epic_id, question, answer_how, options, status, target,
                      link_how, source, external_id, created_at, updated_at, status_at, seq)
SELECT t.reply_code, t.project_id, t.id, t.epic_id, coalesce(t.question, t.summary), t.answer_how, '[]', 'open',
       'thread', 'task', coalesce(i.source, 'migration'), coalesce(i.external_id, t.key),
       t.created_at, t.updated_at, t.created_at, row_number() OVER (ORDER BY t.id)
FROM tasks t LEFT JOIN items i ON i.id = t.origin_item_id
WHERE t.reply_code IS NOT NULL AND t.status IN ('todo', 'in_progress', 'review')
ORDER BY t.id;

INSERT INTO decision_events(decision_id, at, actor, via, kind, payload)
SELECT id, cast(strftime('%s', 'now') AS integer), 'migration', 'migration', 'decision.created',
       json_object('reply_code', reply_code, 'task_id', task_id)
FROM decisions ORDER BY id;
