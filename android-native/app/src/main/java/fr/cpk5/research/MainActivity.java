package fr.cpk5.research;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.Collections;
import java.util.List;

/** Native, local-only UI. No wagering provider, network, analytics or secrets. */
public final class MainActivity extends Activity {
    private static final int BG = Color.rgb(243, 246, 245);
    private static final int INK = Color.rgb(20, 43, 40);
    private static final int MUTED = Color.rgb(67, 91, 87);
    private static final int TEAL = Color.rgb(8, 118, 106);
    private static final int WARNING = Color.rgb(137, 67, 8);
    private List<RaceSnapshot> snapshots = Collections.emptyList();
    private LinearLayout content;
    private int selected = -1;
    private boolean history = false;
    private boolean loadError = false;

    @Override public void onCreate(Bundle savedState) {
        super.onCreate(savedState);
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        try { snapshots = new DemoRepository(getAssets()).list(); }
        catch (Exception failure) { loadError = true; } // Never log input or show a partial result.
        if (savedState != null) {
            selected = savedState.getInt("selected", -1);
            history = savedState.getBoolean("history", false);
        }
        if (selected >= snapshots.size()) selected = -1;
        render();
    }

    @Override public void onSaveInstanceState(Bundle out) {
        out.putInt("selected", selected);
        out.putBoolean("history", history);
        super.onSaveInstanceState(out);
    }

    @Override public void onBackPressed() {
        if (selected != -1 || history) {
            selected = -1;
            history = false;
            render();
        } else super.onBackPressed();
    }

    private void render() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(BG);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            if (android.os.Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(android.view.WindowInsets.Type.systemBars()
                        | android.view.WindowInsets.Type.displayCutout());
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            } else {
                view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                        insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            }
            return insets;
        });
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(20), dp(20), dp(20), dp(24));
        scroll.addView(content);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, -1));
        setContentView(root);
        root.requestApplyInsets();

        text(content, "CPK5 Intelligence", 28, INK, true);
        text(content, "Recherche  •  API v1  •  Hors ligne", 14, MUTED, false);
        LinearLayout notice = card(content);
        text(notice, "DÉMONSTRATION FICTIVE", 15, WARNING, true);
        text(notice, "Aucune course réelle, aucune P5 publiée. Ni pronostic sportif validé ni mise.", 15, INK, false);

        if (loadError) {
            text(content, "Données de démonstration invalides. Aucun classement disponible.", 19, WARNING, true);
            button(content, "Réessayer", () -> recreate());
            return;
        }
        if (selected >= 0) {
            button(content, "← Retour aux courses", () -> { selected = -1; render(); });
            race(snapshots.get(selected));
        } else {
            if (BuildConfig.CONSULTATION_ENABLED) {
                button(content, "Consultation officielle du Quinté+", () ->
                        startActivity(new android.content.Intent(this, ConsultationActivity.class)));
            }
            button(content, history ? "Courses de démonstration" : "Historique de démonstration",
                    () -> { history = !history; render(); });
            text(content, history ? "Historique fictif (aucun gel authentifié)" : "Choisir une date et une course", 21, INK, true);
            for (int i = 0; i < snapshots.size(); i++) {
                final int index = i;
                RaceSnapshot snapshot = snapshots.get(i);
                LinearLayout section = card(content);
                text(section, snapshot.date.toString(), 14, MUTED, false);
                text(section, snapshot.title, 20, INK, true);
                text(section, snapshot.status == RaceSnapshot.Status.ABSTAIN ? "Abstention" : "Classement de démonstration", 15, MUTED, false);
                button(section, "Consulter la course", () -> { selected = index; render(); });
            }
        }
    }

    private void race(RaceSnapshot snapshot) {
        text(content, snapshot.title, 24, INK, true);
        text(content, snapshot.date + "  •  " + snapshot.runners.size() + " partants fictifs", 15, MUTED, false);
        text(content, "Modèle : " + snapshot.modelVersion + "  •  Aucun gel authentifié", 14, MUTED, false);
        if (snapshot.status == RaceSnapshot.Status.ABSTAIN) {
            LinearLayout reason = card(content);
            text(reason, "ABSTENTION", 18, WARNING, true);
            text(reason, snapshot.abstentionReason, 16, INK, false);
            text(reason, "Aucun rang, aucune P5, aucun candidat ni ticket.", 15, MUTED, false);
        } else {
            text(content, "Classement intégral fictif", 21, INK, true);
        }
        for (RaceSnapshot.Runner runner : snapshot.displayOrder()) {
            LinearLayout row = card(content);
            String rank = runner.rank == null ? "" : "Rang fictif " + runner.rank + "  •  ";
            text(row, rank + "N° " + runner.number + " — " + runner.name, 18, INK, true);
            text(row, runner.explanation, 15, INK, false);
            text(row, "P5 : non disponible", 14, MUTED, false);
            if (!runner.missingFactors.isEmpty()) text(row, "Manques : " + String.join(", ", runner.missingFactors), 14, WARNING, false);
        }
        if (snapshot.canPreviewDemo()) {
            LinearLayout preview = card(content);
            text(preview, "Aperçu du brouillon fictif", 19, INK, true);
            text(preview, "Jusqu’à cinq candidats fictifs. Le brouillon ne sera ni enregistré ni transmis.", 15, MUTED, false);
            button(preview, "Vérifier l’aperçu fictif", () -> {
                StringBuilder labels = new StringBuilder();
                for (int number : snapshot.candidates) {
                    if (labels.length() > 0) labels.append("\n");
                    labels.append("N° ").append(number).append(" — ").append(snapshot.runner(number).name);
                }
                new AlertDialog.Builder(this)
                    .setTitle("Brouillon fictif à vérifier")
                    .setMessage("Exemple d’interface uniquement. Aucun pari ni transfert.\n\n" + labels)
                    .setNegativeButton("Annuler", null)
                    .setPositiveButton("J’ai vérifié (simulation)", (dialog, which) ->
                            new AlertDialog.Builder(this).setTitle("Simulation terminée")
                                    .setMessage("Aucun ticket réel créé, transmis ou enregistré.")
                                    .setPositiveButton("Fermer", null).show())
                    .show();
            });
        }
    }

    private void text(LinearLayout parent, String value, int size, int color, boolean bold) {
        TextView label = new TextView(this);
        label.setText(value);
        label.setTextColor(color);
        label.setTextSize(size);
        if (bold) label.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        label.setPadding(0, dp(3), 0, dp(3));
        parent.addView(label, new LinearLayout.LayoutParams(-1, -2));
    }

    private LinearLayout card(LinearLayout parent) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.VERTICAL);
        row.setPadding(dp(16), dp(13), dp(16), dp(13));
        GradientDrawable background = new GradientDrawable();
        background.setColor(Color.WHITE);
        background.setCornerRadius(dp(14));
        background.setStroke(dp(1), Color.rgb(218, 229, 225));
        row.setBackground(background);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.setMargins(0, dp(10), 0, dp(4));
        parent.addView(row, params);
        return row;
    }

    private void button(LinearLayout parent, String label, Runnable action) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setMinHeight(dp(48));
        button.setTextColor(Color.WHITE);
        GradientDrawable background = new GradientDrawable();
        background.setColor(TEAL);
        background.setCornerRadius(dp(9));
        button.setBackground(background);
        button.setOnClickListener(view -> action.run());
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, -2);
        params.setMargins(0, dp(9), 0, dp(5));
        parent.addView(button, params);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
