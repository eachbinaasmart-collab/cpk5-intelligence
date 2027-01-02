package fr.cpk5.research;

import java.time.Instant;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** Read-only mobile projection. Never computes a sporting probability or a selection. */
public final class RaceSnapshot {
    public enum Mode { DEMO, RESEARCH, VALIDATED }
    public enum Status { RANKED, ABSTAIN }

    public static final class Runner {
        public final int number;
        public final String name;
        public final Integer rank;
        public final Double p5;
        public final String explanation;
        public final List<String> missingFactors;

        public Runner(int number, String name, Integer rank, Double p5, String explanation, List<String> missingFactors) {
            require(number > 0, "Numéro invalide");
            this.number = number;
            this.name = nonempty(name);
            this.rank = rank;
            this.p5 = p5;
            this.explanation = nonempty(explanation);
            this.missingFactors = immutable(missingFactors);
            for (String factor : this.missingFactors) nonempty(factor);
        }
    }

    public final String raceId, title, modelVersion, abstentionReason;
    public final LocalDate date;
    public final Mode mode;
    public final Status status;
    public final boolean provenanceVerified;
    public final Instant frozenAt;
    public final List<Runner> runners;
    public final List<Integer> candidates;

    public RaceSnapshot(String schemaVersion, String raceId, String date, String title,
                        String modelVersion, Mode mode, Status status, boolean provenanceVerified,
                        String frozenAt, String abstentionReason, int expectedRunners,
                        List<Runner> runners, List<Integer> candidates) {
        require("1".equals(schemaVersion), "Version API inconnue");
        this.raceId = nonempty(raceId);
        this.date = LocalDate.parse(date);
        this.title = nonempty(title);
        this.modelVersion = nonempty(modelVersion);
        require(mode != null && status != null, "État absent");
        require(mode != Mode.VALIDATED, "Mode validé désactivé : preuves serveur non intégrées");
        this.mode = mode;
        this.status = status;
        this.provenanceVerified = provenanceVerified;
        this.frozenAt = frozenAt == null ? null : Instant.parse(frozenAt);
        this.abstentionReason = abstentionReason;
        this.runners = immutable(runners);
        this.candidates = immutable(candidates);
        require(expectedRunners > 0 && expectedRunners == this.runners.size(), "Liste de partants incomplète");
        Set<Integer> numbers = new HashSet<>();
        Set<Integer> ranks = new HashSet<>();
        boolean ranked = status == Status.RANKED;

        // A research/unauthenticated response must explicitly abstain.
        if (mode != Mode.VALIDATED) require(!provenanceVerified && this.frozenAt == null, "Fausse provenance");
        if (mode == Mode.RESEARCH) require(!ranked, "Recherche non validée");
        if (ranked && mode == Mode.VALIDATED)
            require(provenanceVerified && this.frozenAt != null, "Gel/provenance non vérifié");
        if (!ranked) {
            nonempty(abstentionReason);
            require(this.candidates.isEmpty(), "Candidats interdits pendant l'abstention");
        } else {
            require(abstentionReason == null, "Motif d'abstention contradictoire");
            require(!this.candidates.isEmpty() && this.candidates.size() <= 5, "Limite de cinq candidats");
        }
        for (Runner runner : this.runners) {
            require(numbers.add(runner.number), "Numéro dupliqué");
            if (ranked) {
                require(runner.rank != null && runner.rank >= 1 && runner.rank <= expectedRunners
                        && ranks.add(runner.rank), "Rang absent, invalide ou dupliqué");
                if (mode == Mode.VALIDATED) {
                    require(runner.p5 != null && Double.isFinite(runner.p5)
                            && runner.p5 >= 0 && runner.p5 <= 1, "P5 absente ou invalide");
                } else {
                    require(runner.p5 == null, "P5 interdites en démonstration");
                }
            } else {
                require(runner.rank == null && runner.p5 == null, "Classement/P5 interdits pendant l'abstention");
            }
        }
        Set<Integer> unique = new HashSet<>();
        int previousRank = 0;
        for (Integer candidate : this.candidates) {
            require(candidate != null && numbers.contains(candidate) && unique.add(candidate), "Candidat inconnu ou dupliqué");
            Runner runner = runner(candidate);
            require(runner.rank != null && runner.rank > previousRank, "Ordre des candidats incohérent");
            previousRank = runner.rank;
        }
    }

    public Runner runner(int number) {
        for (Runner runner : runners) if (runner.number == number) return runner;
        throw new IllegalArgumentException("Partant inconnu");
    }

    public List<Runner> displayOrder() {
        List<Runner> ordered = new ArrayList<>(runners);
        ordered.sort((a, b) -> status == Status.RANKED
                ? Integer.compare(a.rank, b.rank) : Integer.compare(a.number, b.number));
        return Collections.unmodifiableList(ordered);
    }

    /** Demo previews are visibly fictional. A real preview requires authenticated integration (not present). */
    public boolean canPreviewDemo() { return mode == Mode.DEMO && status == Status.RANKED; }

    private static String nonempty(String value) {
        require(value != null && !value.trim().isEmpty(), "Champ obligatoire absent");
        return value;
    }
    private static <T> List<T> immutable(List<T> values) {
        require(values != null && !values.contains(null), "Liste invalide");
        return Collections.unmodifiableList(new ArrayList<>(values));
    }
    private static void require(boolean valid, String message) {
        if (!valid) throw new IllegalArgumentException(message);
    }
}
