CREATE TABLE IF NOT EXISTS pmu_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    schema_version TEXT NOT NULL DEFAULT '1',
    snapshot_type TEXT NOT NULL CHECK (snapshot_type IN ('programme', 'participants', 'result')),
    race_date TEXT NOT NULL,
    meeting INTEGER,
    race INTEGER,
    fetched_at TEXT NOT NULL,
    source_url TEXT NOT NULL,
    http_status INTEGER NOT NULL,
    content_type TEXT NOT NULL,
    raw_bytes INTEGER NOT NULL,
    raw_sha256 TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (source_url, fetched_at, raw_sha256)
);

CREATE INDEX IF NOT EXISTS idx_pmu_snapshots_date
    ON pmu_snapshots (race_date, snapshot_type, fetched_at);

CREATE INDEX IF NOT EXISTS idx_pmu_snapshots_race
    ON pmu_snapshots (race_date, meeting, race, snapshot_type, fetched_at);

CREATE INDEX IF NOT EXISTS idx_pmu_snapshots_hash
    ON pmu_snapshots (payload_sha256);
