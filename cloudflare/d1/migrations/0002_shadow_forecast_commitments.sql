-- Append-only pre-race commitments. No historical forecasts are backfilled.
CREATE TABLE IF NOT EXISTS shadow_forecast_commitments (
    race_date TEXT NOT NULL,
    meeting INTEGER NOT NULL CHECK (meeting BETWEEN 1 AND 99),
    race INTEGER NOT NULL CHECK (race BETWEEN 1 AND 99),
    forecast_sha256 TEXT NOT NULL CHECK (length(forecast_sha256) = 64),
    scheduled_start TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (race_date, meeting, race)
);
CREATE TRIGGER IF NOT EXISTS shadow_forecast_no_update
BEFORE UPDATE ON shadow_forecast_commitments
BEGIN SELECT RAISE(ABORT, 'shadow_forecast_immutable'); END;
CREATE TRIGGER IF NOT EXISTS shadow_forecast_no_delete
BEFORE DELETE ON shadow_forecast_commitments
BEGIN SELECT RAISE(ABORT, 'shadow_forecast_immutable'); END;
