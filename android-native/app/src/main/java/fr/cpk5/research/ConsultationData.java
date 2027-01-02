package fr.cpk5.research;

import org.json.*;
import java.time.*;
import java.util.*;

/** A separate, fail-closed projection; no real ranking or model validation. */
final class ConsultationData {
    static final int MAX_BYTES = 1_500_000;
    static final Set<String> CONTEXTS = new HashSet<>(Arrays.asList("PLAT", "HAIES", "STEEPLE_CHASE", "ATTELE_VOLTE",
            "ATTELE_AUTOSTART", "ATTELE_DEPART_INCONNU", "INCONNU"));
    static final Set<String> PHASES = new HashSet<>(Arrays.asList("OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED",
            "OFFICIAL_PUBLIC_RETROSPECTIVE", "OFFICIAL_PUBLIC_PHASE_UNKNOWN"));
    final RaceSnapshot race;
    final JSONObject facts;
    final Instant expires;
    final Instant observed;
    private ConsultationData(RaceSnapshot race, JSONObject facts, Instant expires, Instant observed) {
        this.race = race; this.facts = facts; this.expires = expires; this.observed = observed;
    }

    static ConsultationData decode(String body, LocalDate requested, Instant now) throws Exception {
        check(body.getBytes(java.nio.charset.StandardCharsets.UTF_8).length <= MAX_BYTES);
        RaceSnapshot race = RaceJson.decode(body);
        check(race.mode == RaceSnapshot.Mode.RESEARCH && race.status == RaceSnapshot.Status.ABSTAIN
                && !race.provenanceVerified && race.frozenAt == null && race.candidates.isEmpty());
        check(race.date.equals(requested) && race.raceId.matches(requested + "/R[1-9][0-9]?/C[1-9][0-9]?"));
        JSONObject f = new JSONObject(body).getJSONObject("sporting_facts_v1");
        check("consultation-1".equals(f.getString("contract_revision")) && "QUINTE_PLUS".equals(f.getString("population")));
        check(CONTEXTS.contains(f.getString("discipline_context")) && PHASES.contains(f.getString("phase")));
        Instant start = Instant.parse(f.getString("scheduled_start"));
        check(start.atZone(ZoneId.of("Europe/Paris")).toLocalDate().equals(requested));
        Instant observed = Instant.parse(f.getString("observed_at"));
        Instant expires = Instant.parse(f.getString("expires_at"));
        check(!observed.isAfter(now) && expires.isAfter(now) && !expires.isAfter(observed.plusSeconds(300))
                && !observed.isAfter(expires));
        String phase = f.getString("phase");
        if ("OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED".equals(phase)) check(observed.isBefore(start));
        for (String key : new String[]{"schedule_source", "title_source", "population_source"}) source(f.getJSONObject(key), observed, phase);
        JSONArray rows = f.getJSONArray("runners"), excluded = f.getJSONArray("excluded");
        check(rows.length() == race.runners.size() && f.getInt("declared_count") == rows.length() + excluded.length()
                && f.getInt("declared_count") <= 100);
        Set<Integer> ids = new HashSet<>();
        JSONObject coverage = f.getJSONObject("coverage");
        Set<String> factors = keys(coverage);
        check(factors.size() == 31 && factors.containsAll(Arrays.asList("discipline","speciality","distance_m",
                 "start_mode","surface","terrain","weather","handicap","carried_weight","career_gains")));
        Map<String,Integer> counts = new HashMap<>();
        for (int i=0; i<rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i);
            int n = row.getInt("number"); check(ids.add(n));
            RaceSnapshot.Runner runner = race.runner(n);
            source(row.getJSONObject("identity_source"), observed, phase);
            JSONObject cells = row.getJSONObject("factors");
            check(keys(cells).equals(factors));
            Set<String> missing = new HashSet<>();
            for (String k : factors) {
                JSONObject cell = cells.getJSONObject(k);
                String state = cell.getString("status");
                if ("OBSERVED".equals(state)) {
                    Object value = cell.get("value");
                    check((value instanceof String || value instanceof Number) && "SOURCE_REPORTED".equals(cell.getString("quality"))
                            && cell.isNull("missing_reason"));
                    source(cell.getJSONObject("source"), observed, phase);
                    counts.put(k, counts.getOrDefault(k, 0)+1);
                } else {
                    check("MISSING".equals(state) && cell.isNull("value") && "MISSING".equals(cell.getString("quality"))
                            && !cell.getString("missing_reason").trim().isEmpty());
                    if (!cell.isNull("source")) source(cell.getJSONObject("source"), observed, phase);
                    missing.add(k);
                }
            }
            check(missing.equals(new HashSet<>(runner.missingFactors)));
        }
        for (int i=0; i<excluded.length(); i++) {
            JSONObject np = excluded.getJSONObject(i);
            int number = np.getInt("number");
            check(number > 0 && ids.add(number) && "NON_PARTANT".equals(np.getString("reason"))
                    && !np.getString("name").trim().isEmpty());
            source(np.getJSONObject("identity_source"), observed, phase);
        }
        for (String k : factors) {
            JSONObject c = coverage.getJSONObject(k);
            check(c.getInt("denominator") == rows.length() && c.getInt("observed") == counts.getOrDefault(k, 0));
        }
        return new ConsultationData(race, f, expires, observed);
    }

    static Set<String> keys(JSONObject o) {
        Set<String> result = new HashSet<>();
        Iterator<String> keys = o.keys();
        while (keys.hasNext()) result.add(keys.next());
        return result;
    }

    private static void source(JSONObject s, Instant observed, String phase) throws Exception {
        check("PMU_TURFINFO".equals(s.getString("provider")) && s.getInt("provider_version")==1
                && phase.equals(s.getString("kind"))
                && s.getString("reference").startsWith("https://online.turfinfo.api.pmu.fr/rest/client/61/programme/")
                && s.getString("payload_sha256").matches("[a-f0-9]{64}") && !s.getString("field").trim().isEmpty());
        Instant capture = Instant.parse(s.getString("captured_at"));
        check(capture.equals(Instant.parse(s.getString("available_at"))) && !capture.isAfter(observed)
                && !capture.isBefore(observed.minusSeconds(120)));
    }

    private static void check(boolean valid) { if (!valid) throw new IllegalArgumentException("Projection refusée"); }
}
