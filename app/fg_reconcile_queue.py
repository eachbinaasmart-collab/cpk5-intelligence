"""Persistent, bounded research queue for unattended bulletin cross-checks.

The scheduler only calls tick(). No manual matching, no live model updates.
SQLite must reside on durable storage for unattended operation.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3

from app.fg_auto_reconcile import BulletinReader, MAX_RACES, discover_races, reconcile_batch
from app.pmu_client import PMUError

LAG_DAYS=21
MAX_DISCOVERY=2
MAX_CATCHUP=7


def connect(path):
    db=sqlite3.connect(path,timeout=5)
    db.row_factory=sqlite3.Row
    db.executescript("""
      CREATE TABLE IF NOT EXISTS fg_dates (
        day TEXT PRIMARY KEY, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        next_try TEXT NOT NULL, reason TEXT);
      CREATE TABLE IF NOT EXISTS fg_races (
        day TEXT, meeting INTEGER, race INTEGER, status TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0, next_try TEXT NOT NULL, report TEXT,
        PRIMARY KEY(day,meeting,race), FOREIGN KEY(day) REFERENCES fg_dates(day));
      CREATE TABLE IF NOT EXISTS fg_meta (key TEXT PRIMARY KEY,value TEXT NOT NULL);
    """)
    db.execute("PRAGMA foreign_keys=ON")
    return db


def enqueue(db,day,today):
    if day>today: raise ValueError("Date de course future.")
    db.execute("INSERT OR IGNORE INTO fg_dates(day,status,next_try) VALUES (?,'PENDING',?)",
               (day.isoformat(),today.isoformat()))


def _retry(today,attempts):
    # 1, 2, 4, 7 days: unsupported/late documents cannot monopolize the queue.
    return (today+timedelta(days=min(7,2**min(3,max(0,attempts-1))))).isoformat()


def tick(path, *, today, extra_dates=(), discover=discover_races,
         reconcile=reconcile_batch, reader=None):
    reader=reader or BulletinReader()
    db=connect(path)
    out={"tick":today.isoformat(),"mode":"RESEARCH_POST_RACE_ONLY","discovery":[],"attempts":[],"promotion":"NONE"}
    try:
        # One writer/tick; a crashed run rolls back and can be retried.
        db.execute("BEGIN IMMEDIATE")
        limit=today-timedelta(days=LAG_DAYS)
        cursor=db.execute("SELECT value FROM fg_meta WHERE key='last_auto_date'").fetchone()
        start=date.fromisoformat(cursor[0])+timedelta(days=1) if cursor else limit
        for i in range(min(MAX_CATCHUP,max(0,(limit-start).days+1))):
            day=start+timedelta(days=i);enqueue(db,day,today)
            db.execute("INSERT OR REPLACE INTO fg_meta VALUES ('last_auto_date',?)",(day.isoformat(),))
        for day in extra_dates:enqueue(db,day,today)
        due=today.isoformat()
        days=db.execute("SELECT * FROM fg_dates WHERE status='PENDING' AND next_try<=? ORDER BY next_try,attempts,day LIMIT ?",
                        (due,MAX_DISCOVERY)).fetchall()
        for d in days:
            try:
                targets=discover(date.fromisoformat(d["day"]))
                for m,c in targets:
                    db.execute("INSERT OR IGNORE INTO fg_races(day,meeting,race,status,next_try) VALUES (?,?,?,'PENDING',?)",
                               (d["day"],m,c,due))
                db.execute("UPDATE fg_dates SET status='DISCOVERED',reason=NULL WHERE day=?",(d["day"],))
                out["discovery"].append({"date":d["day"],"races":len(targets)})
            except (PMUError,ValueError,OSError,KeyError,TypeError) as exc:
                attempts=d["attempts"]+1
                db.execute("UPDATE fg_dates SET attempts=?,next_try=?,reason=? WHERE day=?",
                           (attempts,_retry(today,attempts),str(exc)[:800],d["day"]))
                out["discovery"].append({"date":d["day"],"status":"PENDING","reason":str(exc)[:800]})
        rows=db.execute("SELECT * FROM fg_races WHERE status!='RECONCILED' AND next_try<=? ORDER BY CASE WHEN status='DEFERRED_BUDGET' THEN 0 ELSE 1 END,next_try,attempts,day,meeting,race LIMIT ?",
                        (due,MAX_RACES)).fetchall()
        grouped=defaultdict(list)
        for r in rows:grouped[r["day"]].append(r)
        for day,rs in grouped.items():
            requested={(r["meeting"],r["race"]):r for r in rs}
            report=reconcile(date.fromisoformat(day),list(requested),max_races=len(rs),bulletin_reader=reader)
            received={(x["meeting"],x["race"]):x for x in report["races"]}
            if len(received)!=len(report["races"]) or set(received)!=set(requested) or any(x.get("date")!=day for x in received.values()):
                raise ValueError("Réponse de lot incompatible avec la file.")
            for key,x in received.items():
                prev=requested[key]
                deferred=x["status"]=="DEFERRED_BUDGET"
                ok=x["status"]=="RECONCILED" and x.get("result",{}).get("full_rank_labels_eligible") is True
                if deferred:
                    status="DEFERRED_BUDGET"
                    attempts=prev["attempts"]
                else:
                    status="RECONCILED" if ok else "QUARANTINED"
                    attempts=prev["attempts"]+1
                db.execute("UPDATE fg_races SET status=?,attempts=?,next_try=?,report=? WHERE day=? AND meeting=? AND race=?",
                           (status,attempts,due if ok or deferred else _retry(today,attempts),
                            json.dumps(x,ensure_ascii=False,allow_nan=False),day,*key))
                out["attempts"].append({"date":day,"meeting":key[0],"race":key[1],"status":status})
        out["totals"]={r[0]:r[1] for r in db.execute("SELECT status,count(*) FROM fg_races GROUP BY status")}
        out["dates_pending"]=db.execute("SELECT count(*) FROM fg_dates WHERE status='PENDING'").fetchone()[0]
        db.commit();return out
    finally:db.close()
