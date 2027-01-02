package fr.cpk5.research;

import javax.net.ssl.HttpsURLConnection;
import java.net.URI;
import java.net.URL;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.time.*;

final class RemoteConsultation {
    static ConsultationData fetch(String origin, String token, LocalDate date) throws Exception {
        URI base = new URI(origin.trim());
        if (!"https".equals(base.getScheme()) || base.getHost()==null || base.getUserInfo()!=null
                || base.getQuery()!=null || base.getFragment()!=null
                || !(base.getPath().isEmpty() || "/".equals(base.getPath()))
                || token.length()<32 || !token.matches("[!-~]+"))
            throw new IllegalArgumentException("Configuration refusée");
        URL url = base.resolve("/api/mobile/v1/quinte?date=" + date).toURL();
        HttpsURLConnection c = (HttpsURLConnection) url.openConnection();
        try {
            c.setInstanceFollowRedirects(false);
            c.setConnectTimeout(12000);
            c.setReadTimeout(45000);
            c.setRequestMethod("GET");
            c.setRequestProperty("Accept","application/json");
            c.setRequestProperty("Authorization","Bearer "+ token);
            if(c.getResponseCode()!=200 || c.getContentType()==null
                    || !c.getContentType().toLowerCase(java.util.Locale.ROOT).startsWith("application/json")
                    || c.getContentLengthLong()>ConsultationData.MAX_BYTES) throw new IOException("Consultation indisponible");
            try(InputStream in=c.getInputStream(); ByteArrayOutputStream out=new ByteArrayOutputStream()) {
                byte[] buf=new byte[8192];
                for(int n;(n=in.read(buf))!=-1;) {
                    if(out.size()+n>ConsultationData.MAX_BYTES) throw new IOException("Réponse excessive");
                    out.write(buf,0,n);
                }
                return ConsultationData.decode(new String(out.toByteArray(),StandardCharsets.UTF_8),date,Instant.now());
            }
        } finally { c.disconnect(); }
    }
}
