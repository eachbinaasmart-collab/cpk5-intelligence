package fr.cpk5.research;

import org.json.JSONObject;
import org.junit.Test;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import static org.junit.Assert.*;

public class RaceJsonTest {
    private JSONObject fixture(String name) throws Exception {
        try (InputStream input = getClass().getResourceAsStream("/demo-" + name + ".json")) {
            assertNotNull(input);
            return new JSONObject(new String(input.readAllBytes(), StandardCharsets.UTF_8));
        }
    }

    private void reject(JSONObject doc) {
        assertThrows(Exception.class, () -> RaceJson.decode(doc.toString()));
    }

    @Test public void rankedShowsAllSevenInOrder() throws Exception {
        RaceSnapshot snapshot = RaceJson.decode(fixture("ranked").toString());
        assertEquals(7, snapshot.displayOrder().size());
        assertEquals(1, snapshot.displayOrder().get(0).number);
        assertEquals(Arrays.asList(1,2,3,4,5), snapshot.candidates);
        assertTrue(snapshot.canPreviewDemo());
        assertNull(snapshot.runners.get(0).p5);
    }

    @Test public void abstentionShowsRosterWithoutSelection() throws Exception {
        RaceSnapshot snapshot = RaceJson.decode(fixture("abstain").toString());
        assertEquals(7, snapshot.displayOrder().size());
        assertFalse(snapshot.canPreviewDemo());
        assertTrue(snapshot.candidates.isEmpty());
        assertNull(snapshot.runners.get(0).rank);
        assertNull(snapshot.runners.get(0).p5);
    }

    @Test public void rejectsIncompleteRoster() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.put("expected_runners", 8);
        reject(doc);
    }

    @Test public void rejectsDuplicateNumber() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.getJSONArray("runners").getJSONObject(0).put("number", 1);
        reject(doc);
    }

    @Test public void rejectsDuplicateRank() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.getJSONArray("runners").getJSONObject(0).put("rank", 1);
        reject(doc);
    }

    @Test public void rejectsUnknownCandidate() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.getJSONArray("candidates").put(0, 99);
        reject(doc);
    }

    @Test public void rejectsDuplicateCandidate() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.getJSONArray("candidates").put(1, 1);
        reject(doc);
    }

    @Test public void rejectsWrongCandidateOrder() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.getJSONArray("candidates").put(0, 6);
        reject(doc);
    }

    @Test public void rejectsMoreThanFive() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.getJSONArray("candidates").put(6);
        reject(doc);
    }

    @Test public void rejectsRankInAbstention() throws Exception {
        JSONObject doc = fixture("abstain");
        doc.getJSONArray("runners").getJSONObject(0).put("rank", 1);
        reject(doc);
    }

    @Test public void rejectsUnverifiedValidatedResponse() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.put("mode", "VALIDATED");
        reject(doc);
    }

    @Test public void rejectsResearchRanking() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.put("mode", "RESEARCH");
        reject(doc);
    }

    @Test public void rejectsUnknownSchema() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.put("schema_version", "2");
        reject(doc);
    }

    @Test public void rejectsCoercedBoolean() throws Exception {
        JSONObject doc = fixture("ranked");
        doc.put("provenance_verified", "false");
        reject(doc);
    }
}
