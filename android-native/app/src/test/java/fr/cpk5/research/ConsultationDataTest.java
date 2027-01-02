package fr.cpk5.research;

import org.json.JSONObject;
import org.junit.Test;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.LocalDate;
import static org.junit.Assert.*;

public class ConsultationDataTest {
    private static final Instant NOW = Instant.parse("2030-01-02T12:00:00Z");
    private static final LocalDate DAY = LocalDate.parse("2030-01-02");
    private JSONObject fixture() throws Exception {
        try (InputStream in=getClass().getResourceAsStream("/consultation-synthetic.json")) {
            assertNotNull(in);
            return new JSONObject(new String(in.readAllBytes(),StandardCharsets.UTF_8));
        }
    }
    private void reject(JSONObject d) { assertThrows(Exception.class,()->ConsultationData.decode(d.toString(),DAY,NOW)); }
    @Test public void completeConsultation() throws Exception {
        ConsultationData d=ConsultationData.decode(fixture().toString(),DAY,NOW);
        assertEquals(2,d.race.runners.size());
        assertEquals(1,d.facts.getJSONArray("excluded").length());
        assertEquals("ATTELE_AUTOSTART",d.facts.getString("discipline_context"));
        assertTrue(d.race.candidates.isEmpty());
    }
    @Test public void rejectUnknownPopulation() throws Exception {
        JSONObject d=fixture();d.getJSONObject("sporting_facts_v1").put("population","UNKNOWN");reject(d);
    }
    @Test public void rejectDateDivergence() throws Exception {
        JSONObject d=fixture();d.getJSONObject("sporting_facts_v1").put("scheduled_start","2030-01-03T14:00:00Z");reject(d);
    }
    @Test public void rejectExpired() throws Exception {
        JSONObject d=fixture();d.getJSONObject("sporting_facts_v1").put("expires_at","2030-01-02T12:00:00Z");reject(d);
    }
    @Test public void rejectRosterShrink() throws Exception {
        JSONObject d=fixture();d.getJSONArray("runners").remove(1);d.put("expected_runners",1);reject(d);
    }
    @Test public void rejectSelfCertifiedZeroP5() throws Exception {
        JSONObject d=fixture();d.put("mode","VALIDATED");d.put("status","RANKED");d.put("provenance_verified",true);
        d.put("frozen_at","2030-01-03T14:00:00Z");d.put("abstention_reason",JSONObject.NULL);
        d.getJSONArray("runners").getJSONObject(0).put("rank",1).put("p5",0);
        d.getJSONArray("runners").getJSONObject(1).put("rank",2).put("p5",0);
        d.getJSONArray("candidates").put(1);
        reject(d);
    }
    @Test public void rejectDuplicateNonRunner() throws Exception {
        JSONObject d=fixture();d.getJSONObject("sporting_facts_v1").getJSONArray("excluded").getJSONObject(0).put("number",1);reject(d);
    }
    @Test public void rejectWrongCoverage() throws Exception {
        JSONObject d=fixture();d.getJSONObject("sporting_facts_v1").getJSONObject("coverage").getJSONObject("wins").put("observed",2);reject(d);
    }
    @Test public void rejectWrongSource() throws Exception {
        JSONObject d=fixture();d.getJSONObject("sporting_facts_v1").getJSONObject("population_source").put("provider","OTHER");reject(d);
    }
    @Test public void rejectOversize() throws Exception {
        JSONObject d=fixture();d.put("padding","x".repeat(ConsultationData.MAX_BYTES+1));reject(d);
    }
}
