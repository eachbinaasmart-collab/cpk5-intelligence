package fr.cpk5.research;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.List;

/** Strict types at the versioned API boundary; no permissive coercion/default prediction. */
public final class RaceJson {
    private RaceJson() {}

    public static RaceSnapshot decode(String text) throws JSONException {
        JSONObject obj = new JSONObject(text);
        JSONArray rows = obj.getJSONArray("runners");
        List<RaceSnapshot.Runner> runners = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i);
            Object rank = row.get("rank");
            Object p5 = row.get("p5");
            List<String> missing = new ArrayList<>();
            JSONArray factors = row.getJSONArray("missing_factors");
            for (int j = 0; j < factors.length(); j++) missing.add(string(factors.get(j)));
            runners.add(new RaceSnapshot.Runner(integer(row.get("number")), string(row.get("name")),
                    rank == JSONObject.NULL ? null : integer(rank),
                    p5 == JSONObject.NULL ? null : decimal(p5), string(row.get("explanation")), missing));
        }
        List<Integer> candidates = new ArrayList<>();
        JSONArray picks = obj.getJSONArray("candidates");
        for (int i = 0; i < picks.length(); i++) candidates.add(integer(picks.get(i)));
        Object provenance = obj.get("provenance_verified");
        if (!(provenance instanceof Boolean)) throw new JSONException("Booléen requis");
        return new RaceSnapshot(string(obj.get("schema_version")), string(obj.get("race_id")),
                string(obj.get("date")), string(obj.get("title")), string(obj.get("model_version")),
                RaceSnapshot.Mode.valueOf(string(obj.get("mode"))), RaceSnapshot.Status.valueOf(string(obj.get("status"))),
                (Boolean) provenance, nullableString(obj.get("frozen_at")), nullableString(obj.get("abstention_reason")),
                integer(obj.get("expected_runners")), runners, candidates);
    }

    private static String nullableString(Object value) throws JSONException {
        return value == JSONObject.NULL ? null : string(value);
    }
    private static String string(Object value) throws JSONException {
        if (!(value instanceof String)) throw new JSONException("Texte requis");
        return (String) value;
    }
    private static double decimal(Object value) throws JSONException {
        if (!(value instanceof Number)) throw new JSONException("Nombre requis");
        return ((Number) value).doubleValue();
    }
    private static int integer(Object value) throws JSONException {
        double number = decimal(value);
        if (!Double.isFinite(number) || number != Math.rint(number)
                || number < Integer.MIN_VALUE || number > Integer.MAX_VALUE) throw new JSONException("Entier requis");
        return (int) number;
    }
}
