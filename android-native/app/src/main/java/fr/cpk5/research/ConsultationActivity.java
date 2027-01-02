package fr.cpk5.research;

import android.app.Activity;
import android.os.*;
import android.graphics.Color;
import android.text.InputType;
import android.widget.*;
import android.view.WindowManager;
import org.json.*;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;

/** Neutral interim consultation UI. No UX tokens are integrated before Dot approval. */
public final class ConsultationActivity extends Activity {
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private LinearLayout result;
    private Button load;
    private ConsultationData current;
    private EditText origin, date, token;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(24,24,24,24);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if(Build.VERSION.SDK_INT>=30) {
                android.graphics.Insets i=insets.getInsets(android.view.WindowInsets.Type.systemBars());
                v.setPadding(24+i.left,24+i.top,24+i.right,24+i.bottom);
            }
            return insets;
        });
        scroll.addView(root);setContentView(scroll);
        text(root,"Consultation officielle Quinté+",23);
        text(root,"Lecture seule • aucune prédiction • données non authentifiées D1",16);
        origin=input(root,"Adresse HTTPS du service privé",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);
        date=input(root,"Date du programme (Paris), AAAA-MM-JJ",InputType.TYPE_CLASS_DATETIME);
        date.setText(LocalDate.now(ZoneId.of("Europe/Paris")).toString());
        token=input(root,"Jeton lecture privée (non enregistré)",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
        load=new Button(this);load.setText("Consulter");root.addView(load);
        result = new LinearLayout(this);result.setOrientation(LinearLayout.VERTICAL);root.addView(result);
        load.setOnClickListener(v->query());
    }
    private EditText input(LinearLayout root,String label,int type) {
        text(root,label,15);EditText edit=new EditText(this);edit.setInputType(type);edit.setSaveEnabled(false);
        edit.setSingleLine(true);root.addView(edit);return edit;
    }
    private void query() {
        current=null;handler.removeCallbacksAndMessages(null);result.removeAllViews();
        LocalDate day;
        try {day=LocalDate.parse(date.getText().toString().trim());}
        catch(Exception ex){text(result,"Date invalide.",16);return;}
        String url=origin.getText().toString(), credential=token.getText().toString();
        token.setText("");load.setEnabled(false);text(result,"Chargement…",16);
        io.submit(()->{
            ConsultationData data=null;
            try { data=RemoteConsultation.fetch(url,credential,day); } catch(Exception ignored) {}
            final ConsultationData received=data;
            runOnUiThread(()->{if(isDestroyed()||isFinishing())return;load.setEnabled(true);
                result.removeAllViews();
                if(received==null){text(result,"Consultation indisponible : accès, réseau, source ou contrat non vérifié. Aucun résultat conservé.",16);return;}
                current=received;render();
            });
        });
    }
    private void render() {
        result.removeAllViews();
        if(current==null||!current.expires.isAfter(Instant.now())){current=null;text(result,"Données périmées. Relancer la consultation.",16);return;}
        try {
            JSONObject f=current.facts;
            text(result,current.race.title+" — "+current.race.raceId,22);
            text(result,"QUINTÉ+ désigné • "+f.getString("discipline_context")+" • "+f.getString("phase"),16);
            text(result,"Départ officiel : "+f.getString("scheduled_start")+"\nObservation : "+current.observed+"\nExpire : "+current.expires,15);
            text(result,"ABSTENTION — "+current.race.abstentionReason,18);
            text(result,"Vigie : "+current.race.runners.size()+" partants / "+f.getInt("declared_count")+" déclarés",18);
            JSONObject coverage=f.getJSONObject("coverage");
            JSONArray rows=f.getJSONArray("runners"), np=f.getJSONArray("excluded");
            for(int i=0;i<rows.length();i++){
                JSONObject row=rows.getJSONObject(i);
                RaceSnapshot.Runner runner=current.race.runner(row.getInt("number"));
                text(result,"N° "+runner.number+" — "+runner.name,20);
                text(result,runner.explanation+" • "+runner.missingFactors.size()+" manques",15);
                JSONObject cells=row.getJSONObject("factors");
                Button details=new Button(this);details.setText("Atlas — facteurs et provenance");result.addView(details);
                LinearLayout panel=new LinearLayout(this);panel.setOrientation(LinearLayout.VERTICAL);panel.setVisibility(android.view.View.GONE);result.addView(panel);
                for(String field:new TreeSet<>(ConsultationData.keys(cells))){
                    JSONObject c=cells.getJSONObject(field);
                    JSONObject src=c.optJSONObject("source");
                    String line=field+" : "+(c.isNull("value")?"Manquant ("+c.getString("missing_reason")+")":c.get("value")+" — "+c.getString("quality"));
                    if(src!=null)line+="\n"+src.getString("provider")+" / "+src.getString("field")+" / "+src.getString("available_at");
                    text(panel,line,14);
                }
                details.setOnClickListener(v->panel.setVisibility(panel.getVisibility()==android.view.View.VISIBLE?android.view.View.GONE:android.view.View.VISIBLE));
            }
            if(np.length()>0){text(result,"Non-partants (hors dénominateur)",18);
                for(int i=0;i<np.length();i++){JSONObject n=np.getJSONObject(i);text(result,"N° "+n.getInt("number")+" — "+n.getString("name")+" • NON_PARTANT",15);}}
            text(result,"Couverture des facteurs (présence, pas performance)",18);
            for(String k:new TreeSet<>(ConsultationData.keys(coverage))){JSONObject c=coverage.getJSONObject(k);
                text(result,k+" : "+c.getInt("observed")+"/"+c.getInt("denominator"),14);}
            handler.postDelayed(()->{if(current!=null)render();},Math.max(1,Duration.between(Instant.now(),current.expires).toMillis()+1));
        }catch(Exception ex){current=null;result.removeAllViews();text(result,"Contrat incohérent, consultation refusée.",16);}
    }
    @Override protected void onResume(){super.onResume();if(current!=null&&!current.expires.isAfter(Instant.now()))render();}
    @Override protected void onDestroy(){handler.removeCallbacksAndMessages(null);io.shutdownNow();current=null;super.onDestroy();}
    private void text(LinearLayout root,String s,int size){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(Color.rgb(20,43,40));t.setPadding(0,8,0,8);root.addView(t);}
}
