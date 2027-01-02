package fr.cpk5.research;

import java.util.List;

/** Transport boundary for a future versioned, authenticated, read-only HTTPS service. */
public interface RaceRepository {
    List<RaceSnapshot> list() throws Exception;
}
