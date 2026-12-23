"""Schema migrations, applied in order by PRAGMA user_version. Never edit a shipped entry:
append a new one instead. All times are unix milliseconds."""

MIGRATIONS: list[tuple[int, str]] = [
    (1, """
CREATE TABLE projects(
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  slug TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  defaults_json TEXT NOT NULL DEFAULT '{}',
  cover_video_id TEXT,
  source_dir TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  archived_at INTEGER
);
CREATE TABLE episodes(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  number INTEGER,
  title TEXT NOT NULL,
  position REAL NOT NULL,
  notes TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX episodes_project ON episodes(project_id, position);
CREATE TABLE shots(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  episode_id TEXT REFERENCES episodes(id) ON DELETE SET NULL,
  code TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  position REAL NOT NULL,
  mode TEXT NOT NULL DEFAULT 'ref2va',
  prompt TEXT NOT NULL DEFAULT '',
  seconds REAL NOT NULL DEFAULT 10,
  spec_json TEXT NOT NULL DEFAULT '{}',
  picked_video_id TEXT,
  notes TEXT NOT NULL DEFAULT '',
  source_path TEXT,
  source_sha TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX shots_project ON shots(project_id, episode_id, position);
CREATE TABLE assets(
  id TEXT PRIMARY KEY,
  sha256 TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL,
  ext TEXT NOT NULL,
  size INTEGER,
  width INTEGER,
  height INTEGER,
  duration REAL,
  name TEXT NOT NULL,
  stored_path TEXT NOT NULL,
  source_path TEXT,
  tags_json TEXT NOT NULL DEFAULT '[]',
  created_at INTEGER NOT NULL,
  deleted_at INTEGER
);
CREATE TABLE asset_links(
  asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  role TEXT NOT NULL DEFAULT 'other',
  display_name TEXT,
  PRIMARY KEY(asset_id, project_id)
);
CREATE TABLE shot_refs(
  shot_id TEXT NOT NULL REFERENCES shots(id) ON DELETE CASCADE,
  role TEXT NOT NULL,
  ord INTEGER NOT NULL,
  asset_id TEXT NOT NULL REFERENCES assets(id),
  PRIMARY KEY(shot_id, role, ord)
);
CREATE TABLE comfy_uploads(
  sha256 TEXT PRIMARY KEY,
  comfy_name TEXT NOT NULL,
  uploaded_at INTEGER NOT NULL
);
CREATE TABLE jobs(
  id TEXT PRIMARY KEY,
  project_id TEXT,
  episode_id TEXT,
  shot_id TEXT,
  batch_id TEXT,
  title TEXT NOT NULL DEFAULT '',
  mode TEXT NOT NULL,
  spec_json TEXT NOT NULL,
  state TEXT NOT NULL,
  hold INTEGER NOT NULL DEFAULT 0,
  priority INTEGER NOT NULL DEFAULT 0,
  position REAL NOT NULL,
  attempt INTEGER NOT NULL DEFAULT 0,
  retry_of TEXT,
  prompt_id TEXT UNIQUE,
  comfy_number INTEGER,
  graph_json TEXT,
  output_prefix TEXT,
  phase_map_json TEXT,
  derived_json TEXT,
  created_at INTEGER NOT NULL,
  queued_at INTEGER,
  submitted_at INTEGER,
  started_at INTEGER,
  first_step_at INTEGER,
  sampling_end_at INTEGER,
  finished_at INTEGER,
  phases_json TEXT,
  steps_total INTEGER,
  steps_done INTEGER NOT NULL DEFAULT 0,
  step_times_json TEXT,
  eta_json TEXT,
  cold_json TEXT,
  cached_nodes_json TEXT,
  error_kind TEXT,
  error_json TEXT,
  resources_json TEXT,
  resource_series_json TEXT,
  output_video_id TEXT,
  warnings_json TEXT,
  updated_at INTEGER NOT NULL
);
CREATE INDEX jobs_queue ON jobs(state, hold, priority DESC, position);
CREATE INDEX jobs_shot ON jobs(shot_id);
CREATE INDEX jobs_created ON jobs(created_at DESC);
CREATE TABLE videos(
  id TEXT PRIMARY KEY,
  path TEXT NOT NULL,
  path_key TEXT NOT NULL UNIQUE,
  root TEXT,
  folder TEXT,
  name TEXT NOT NULL,
  source TEXT NOT NULL,
  job_id TEXT,
  project_id TEXT,
  episode_id TEXT,
  shot_id TEXT,
  size INTEGER,
  mtime INTEGER,
  ctime INTEGER,
  container TEXT,
  vcodec TEXT,
  vprofile TEXT,
  pix_fmt TEXT,
  width INTEGER,
  height INTEGER,
  fps REAL,
  frames INTEGER,
  duration REAL,
  bitrate INTEGER,
  acodec TEXT,
  a_rate INTEGER,
  a_channels INTEGER,
  probe_json TEXT,
  mode TEXT,
  prompt_text TEXT,
  params_json TEXT,
  wb_json TEXT,
  comfy_prompt_id TEXT,
  run_seconds REAL,
  run_exact INTEGER NOT NULL DEFAULT 0,
  started_at INTEGER,
  finished_at INTEGER,
  rating INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'pending',
  favorite INTEGER NOT NULL DEFAULT 0,
  title TEXT,
  note TEXT NOT NULL DEFAULT '',
  tags_json TEXT NOT NULL DEFAULT '[]',
  missing INTEGER NOT NULL DEFAULT 0,
  trashed_at INTEGER,
  indexed_at INTEGER NOT NULL,
  poster TEXT,
  sprite TEXT,
  sprite_cols INTEGER,
  sprite_rows INTEGER,
  sprite_n INTEGER,
  peaks TEXT,
  cuts_json TEXT,
  speech_json TEXT,
  loudness REAL,
  analysis_state TEXT NOT NULL DEFAULT 'none',
  analysis_version INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX videos_mtime ON videos(mtime DESC);
CREATE INDEX videos_project ON videos(project_id);
CREATE INDEX videos_shot ON videos(shot_id);
CREATE INDEX videos_job ON videos(job_id);
CREATE TABLE markers(
  id TEXT PRIMARY KEY,
  video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
  t REAL NOT NULL,
  text TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE TABLE exports(
  id TEXT PRIMARY KEY,
  project_id TEXT,
  episode_id TEXT,
  title TEXT NOT NULL DEFAULT '',
  mode TEXT NOT NULL,
  inputs_json TEXT NOT NULL,
  out_path TEXT,
  state TEXT NOT NULL,
  progress REAL NOT NULL DEFAULT 0,
  error TEXT,
  size INTEGER,
  duration REAL,
  video_id TEXT,
  created_at INTEGER NOT NULL,
  finished_at INTEGER
);
CREATE TABLE presets(
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  body_json TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE TABLE eta_samples(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_key TEXT NOT NULL UNIQUE,
  source TEXT NOT NULL,
  family TEXT NOT NULL,
  tokens REAL NOT NULL,
  frames INTEGER,
  width INTEGER,
  height INTEGER,
  n_refs INTEGER,
  steps INTEGER,
  step_median REAL,
  prep_s REAL,
  load_s REAL,
  decode_s REAL,
  save_s REAL,
  total_s REAL,
  cold INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);
CREATE TABLE alerts(
  id TEXT PRIMARY KEY,
  level TEXT NOT NULL,
  code TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  acked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE sessions(
  token_hash TEXT PRIMARY KEY,
  created_at INTEGER NOT NULL,
  last_seen INTEGER NOT NULL,
  ip TEXT,
  ua TEXT
);
CREATE TABLE log_runs(
  run_key TEXT PRIMARY KEY,
  finished_at INTEGER NOT NULL,
  seconds REAL NOT NULL,
  steps INTEGER,
  s_per_it REAL,
  sampling_s REAL,
  log_file TEXT
);
"""),
    # v2: several compute backends (this PC + cloud machines). Everything that existed before ran locally.
    (2, """
ALTER TABLE jobs ADD COLUMN backend TEXT NOT NULL DEFAULT 'local';
CREATE INDEX jobs_backend ON jobs(backend, state);
ALTER TABLE videos ADD COLUMN backend TEXT;
ALTER TABLE eta_samples ADD COLUMN backend TEXT NOT NULL DEFAULT 'local';
CREATE TABLE comfy_uploads_v2(
  backend TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  comfy_name TEXT NOT NULL,
  uploaded_at INTEGER NOT NULL,
  PRIMARY KEY(backend, sha256)
);
INSERT INTO comfy_uploads_v2(backend, sha256, comfy_name, uploaded_at)
  SELECT 'local', sha256, comfy_name, uploaded_at FROM comfy_uploads;
DROP TABLE comfy_uploads;
ALTER TABLE comfy_uploads_v2 RENAME TO comfy_uploads;
CREATE TABLE backend_sessions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  backend TEXT NOT NULL,
  started_at INTEGER NOT NULL,
  ended_at INTEGER
);
CREATE INDEX backend_sessions_time ON backend_sessions(backend, started_at);
"""),
]
