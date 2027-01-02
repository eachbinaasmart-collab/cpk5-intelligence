-- Candidate index, not an attestation: all selected raw snapshots must be re-read.
-- Participants/results already have the durable idx_pmu_snapshots_race index.
CREATE TABLE IF NOT EXISTS ordinary_programme_refs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    race_date TEXT NOT NULL,
    meeting INTEGER NOT NULL,
    race INTEGER NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES pmu_snapshots(snapshot_id),
    UNIQUE(snapshot_id, meeting, race)
);
CREATE INDEX IF NOT EXISTS idx_ordinary_programme_day_seq
    ON ordinary_programme_refs(race_date, seq);
CREATE INDEX IF NOT EXISTS idx_ordinary_programme_race
    ON ordinary_programme_refs(race_date, meeting, race, snapshot_id);

-- Include every candidate attelé pre-start card; Python independently decides
-- the explicit ordinary population and applies both authenticated timestamps.
CREATE TRIGGER IF NOT EXISTS index_ordinary_programme_insert
AFTER INSERT ON pmu_snapshots WHEN NEW.snapshot_type='programme'
BEGIN
    INSERT OR IGNORE INTO ordinary_programme_refs(race_date,meeting,race,snapshot_id)
    SELECT NEW.race_date, json_extract(CASE WHEN m.type='object' THEN m.value ELSE '{}' END,'$.numOfficiel'),
           json_extract(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.numOrdre'), NEW.snapshot_id
    FROM json_each(CASE WHEN json_valid(NEW.payload_json) THEN
        COALESCE(json_extract(NEW.payload_json,'$.programme.reunions'),json_extract(NEW.payload_json,'$.reunions'))
        ELSE '[]' END) m
    CROSS JOIN json_each(CASE WHEN m.type='object' THEN m.value ELSE '{}' END,'$.courses') c
    WHERE json_extract(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.discipline')='ATTELE'
      AND json_extract(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.statut') IN ('PROGRAMMEE','COURSE_NON_PARTIE','ROUGE_AUX_PARTANTS','DEPART_DANS_TROIS_MINUTES')
      AND json_type(CASE WHEN m.type='object' THEN m.value ELSE '{}' END,'$.numOfficiel')='integer' AND json_extract(CASE WHEN m.type='object' THEN m.value ELSE '{}' END,'$.numOfficiel') BETWEEN 1 AND 99
      AND json_type(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.numOrdre')='integer' AND json_extract(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.numOrdre') BETWEEN 1 AND 99;
END;

-- Legacy backfill is deterministic and idempotent. Review D1 quota/size before
-- applying in production. A failed migration must not publish a complete index.
INSERT OR IGNORE INTO ordinary_programme_refs(race_date,meeting,race,snapshot_id)
SELECT s.race_date,json_extract(CASE WHEN m.type='object' THEN m.value ELSE '{}' END,'$.numOfficiel'),json_extract(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.numOrdre'),s.snapshot_id
FROM pmu_snapshots s
CROSS JOIN json_each(CASE WHEN json_valid(s.payload_json) THEN
    COALESCE(json_extract(s.payload_json,'$.programme.reunions'),json_extract(s.payload_json,'$.reunions'))
    ELSE '[]' END) m
CROSS JOIN json_each(CASE WHEN m.type='object' THEN m.value ELSE '{}' END,'$.courses') c
WHERE s.snapshot_type='programme' AND json_extract(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.discipline')='ATTELE'
  AND json_extract(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.statut') IN ('PROGRAMMEE','COURSE_NON_PARTIE','ROUGE_AUX_PARTANTS','DEPART_DANS_TROIS_MINUTES')
  AND json_type(CASE WHEN m.type='object' THEN m.value ELSE '{}' END,'$.numOfficiel')='integer' AND json_extract(CASE WHEN m.type='object' THEN m.value ELSE '{}' END,'$.numOfficiel') BETWEEN 1 AND 99
  AND json_type(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.numOrdre')='integer' AND json_extract(CASE WHEN c.type='object' THEN c.value ELSE '{}' END,'$.numOrdre') BETWEEN 1 AND 99;
