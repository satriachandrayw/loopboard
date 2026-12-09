-- Task goal and labels. Expand-only: one new column and two new tables, nothing dropped or rebuilt.
-- priority, type, done_when and description already exist on tasks.

alter table tasks add column goal text check (goal is null or length(goal) <= 100);

create table labels (
  id integer primary key autoincrement,
  project_id integer not null references projects(id),
  name text not null check (length(name) between 1 and 32),
  created_at integer not null,
  unique (project_id, name)
);

create table task_labels (
  task_id integer not null references tasks(id),
  label_id integer not null references labels(id),
  primary key (task_id, label_id)
);

create index task_labels_label_id on task_labels(label_id);
