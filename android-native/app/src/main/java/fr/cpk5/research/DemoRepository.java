package fr.cpk5.research;

import android.content.res.AssetManager;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

final class DemoRepository implements RaceRepository {
    private final AssetManager assets;
    DemoRepository(AssetManager assets) { this.assets = assets; }
    @Override public List<RaceSnapshot> list() throws Exception {
        List<RaceSnapshot> snapshots = new ArrayList<>();
        for (String name : new String[]{"demo-ranked.json", "demo-abstain.json"}) {
            try (InputStream input = assets.open(name); ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[4096];
                for (int count; (count = input.read(buffer)) != -1;) output.write(buffer, 0, count);
                RaceSnapshot snapshot = RaceJson.decode(new String(output.toByteArray(), StandardCharsets.UTF_8));
                if (snapshot.mode != RaceSnapshot.Mode.DEMO)
                    throw new IllegalArgumentException("Uniquement des fixtures fictives");
                snapshots.add(snapshot);
            }
        }
        return Collections.unmodifiableList(snapshots);
    }
}
