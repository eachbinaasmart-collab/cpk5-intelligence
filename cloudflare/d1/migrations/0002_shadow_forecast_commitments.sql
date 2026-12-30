-- Private append-only research journal. No historical rows are backfilled.
CREATE TABLE IF NOT EXISTS shadow_forecast_commitments (
    race_date TEXT NOT NULL,
    meeting INTEGER NOT NULL CHECK (meeting BETWEEN 1 AND 99),
    race INTEGER NOT NULL CHECK (race BETWEEN 1 AND 99),
    forecast_sha256 TEXT NOT NULL CHECK (length(forecast_sha256) = 64),
    scheduled_start TEXT NOT NULL,
    forecast_json TEXT NOT NULL CHECK (json_valid(forecast_json)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (race_date, meeting, race)
);
CREATE TABLE IF NOT EXISTS shadow_settlements (
    race_date TEXT NOT NULL,
    meeting INTEGER NOT NULL,
    race INTEGER NOT NULL,
    forecast_sha256 TEXT NOT NULL CHECK (length(forecast_sha256) = 64),
    settlement_sha256 TEXT NOT NULL CHECK (length(settlement_sha256) = 64),
    settlement_json TEXT NOT NULL CHECK (json_valid(settlement_json)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (race_date, meeting, race),
    FOREIGN KEY (race_date, meeting, race)
        REFERENCES shadow_forecast_commitments (race_date, meeting, race)
);
CREATE TABLE IF NOT EXISTS shadow_cycles (
    race_date TEXT NOT NULL,
    cycle_sha256 TEXT NOT NULL CHECK (length(cycle_sha256) = 64),
    cycle_json TEXT NOT NULL CHECK (json_valid(cycle_json)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (race_date, cycle_sha256)
);
CREATE TRIGGER IF NOT EXISTS shadow_forecast_no_update
BEFORE UPDATE ON shadow_forecast_commitments
BEGIN SELECT RAISE(ABORT, 'shadow_forecast_immutable'); END;
CREATE TRIGGER IF NOT EXISTS shadow_forecast_no_delete
BEFORE DELETE ON shadow_forecast_commitments
BEGIN SELECT RAISE(ABORT, 'shadow_forecast_immutable'); END;
CREATE TRIGGER IF NOT EXISTS shadow_settlement_no_update
BEFORE UPDATE ON shadow_settlements
BEGIN SELECT RAISE(ABORT, 'shadow_settlement_immutable'); END;
CREATE TRIGGER IF NOT EXISTS shadow_settlement_no_delete
BEFORE DELETE ON shadow_settlements
BEGIN SELECT RAISE(ABORT, 'shadow_settlement_immutable'); END;
CREATE TRIGGER IF NOT EXISTS shadow_cycle_no_update
BEFORE UPDATE ON shadow_cycles
BEGIN SELECT RAISE(ABORT, 'shadow_cycle_immutable'); END;
CREATE TRIGGER IF NOT EXISTS shadow_cycle_no_delete
BEFORE DELETE ON shadow_cycles
BEGIN SELECT RAISE(ABORT, 'shadow_cycle_immutable'); END;
