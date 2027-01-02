import hashlib
import io
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from app.shadow_journal import ShadowJournal, encode_document
from scripts.live_pilot import GUARD, freeze_shadow, settle, write_once
from test_shadow_research import quint_capture
from test_sporting_pipeline import START


class Response(io.BytesIO):
    status = 200


class JournalAPI:
    """Simulated transport; never connects to actual D1."""
    def __init__(self):
        self.row=None
        self.cycle=None
        self.clock=START-timedelta(minutes=9)
        self.calls=[]

    def __call__(self, req, *, timeout):
        u=urlsplit(req.full_url)
        query={key:value[0] for key,value in parse_qs(u.query).items()}
        method=req.get_method()
        token=req.get_header("Authorization")
        self.calls.append((method,u.path,token))
        data=json.loads(req.data) if method=="POST" else None
        if method=="POST":
            assert token=="Bearer writer"
        if u.path=="/v1/shadow-forecasts":
            if data is not None:
                self.row={**data,"created_at":self.clock.isoformat(),
                          "settlement_sha256":None,"settlement_json":None,"settlement_created_at":None}
            answer={k:self.row[k] for k in ("race_date","meeting","race","forecast_sha256","scheduled_start","created_at")}
        elif u.path=="/v1/shadow-journal":
            assert token=="Bearer reader"
            if "race_date" in query:
                answer=self.row
            else:
                answer={"results":[] if self.row is None else [
                    {k:v for k,v in self.row.items() if k not in ("forecast_json","settlement_json")}],
                        "next_after":None}
        elif u.path=="/v1/shadow-settlements":
            if data is not None:
                self.row.update(settlement_sha256=data["settlement_sha256"],
                    settlement_json=data["settlement_json"],settlement_created_at=self.clock.isoformat())
            answer={k:self.row[k] for k in ("race_date","meeting","race","forecast_sha256","settlement_sha256")}
            answer["created_at"]=self.row["settlement_created_at"]
        elif u.path=="/v1/shadow-cycles":
            if data is not None:
                self.cycle={**data,"created_at":self.clock.isoformat()}
                answer={k:v for k,v in self.cycle.items() if k!="cycle_json"}
            elif "cycle_sha256" in query:
                answer=self.cycle
            else:
                answer={"results":[] if self.cycle is None else [{k:v for k,v in self.cycle.items() if k!="cycle_json"}],
                        "next_after":None}
        else:
            raise AssertionError(u.path)
        return Response(json.dumps(answer).encode())


class DurableJournalTests(unittest.TestCase):
    def test_restart_and_settlement_recovery_with_exact_bytes(self):
        pre,after,result=quint_capture()
        api=JournalAPI()
        journal=ShadowJournal("https://archive.example","reader",write_token="writer",opener=api)
        read_only=ShadowJournal("https://archive.example","reader",opener=api)
        self.assertEqual(journal.listing(),[])
        f=freeze_shadow(pre,1,1,clock=lambda:START-timedelta(minutes=10))
        raw=encode_document(f)
        digest=hashlib.sha256(raw.encode()).hexdigest()
        self.assertEqual(journal.save_forecast(f,digest,guard=GUARD)["forecast_sha256"],digest)
        with tempfile.TemporaryDirectory() as d1:
            self.assertEqual(read_only.restore(d1),1)
            path=next(Path(d1).rglob("forecast.json"))
            self.assertEqual(path.read_text(),raw)
            receipt=json.loads((path.parent/"forecast-receipt.json").read_text())
            self.assertEqual(receipt["sha256"],digest)
            # Crash after remote commit but before local receipt: recover exact
            # existing bytes and original independent timestamp; no new POST.
            (path.parent/"forecast-receipt.json").unlink()
            before_posts=sum(method=="POST" for method,_,_ in api.calls)
            self.assertEqual(read_only.restore(d1),1)
            recovered=json.loads((path.parent/"forecast-receipt.json").read_text())
            self.assertEqual(recovered,receipt)
            self.assertEqual(sum(method=="POST" for method,_,_ in api.calls),before_posts)
            api.clock=START+timedelta(minutes=21)
            s=settle(path,digest,participants_reader=lambda *_:after,result_reader=lambda *_:result,
                     clock=lambda:START+timedelta(minutes=20))
            sraw=encode_document(s)
            ssha=hashlib.sha256(sraw.encode()).hexdigest()
            journal.save_settlement(f,s,ssha)
            journal.save_cycle(f["race_date"],{"mode":"SHADOW_RESEARCH_CYCLE","entries":[{"status":"MISSED_PRE_START"}]})
            self.assertEqual(json.loads(api.cycle["cycle_json"])["entries"][0]["status"],"MISSED_PRE_START")
            self.assertEqual(read_only.latest_cycle(f["race_date"])["entries"][0]["status"],"MISSED_PRE_START")
        # First workspace is gone; restore into a brand-new runner.
        with tempfile.TemporaryDirectory() as d2:
            self.assertEqual(read_only.restore(d2),1)
            path=next(Path(d2).rglob("forecast.json"))
            self.assertEqual(path.read_text(),raw)
            self.assertEqual((path.parent/"settlement.json").read_text(),sraw)
            self.assertEqual(json.loads((path.parent/"settlement-receipt.json").read_text())["sha256"],ssha)
            path.write_text("{}")
            with self.assertRaises(ValueError):
                read_only.restore(d2)
            self.assertEqual(path.read_text(),"{}")
        self.assertTrue(all(token=="Bearer writer" for method,_,token in api.calls if method=="POST"))
        self.assertTrue(all(token=="Bearer reader" for method,path,token in api.calls
                            if method=="GET" and path=="/v1/shadow-journal"))

    def test_invalid_durable_document_and_wrong_token_refused(self):
        pre,_,_=quint_capture()
        f=freeze_shadow(pre,1,1,clock=lambda:START-timedelta(minutes=10))
        api=JournalAPI()
        journal=ShadowJournal("https://archive.example","reader",write_token="writer",opener=api)
        digest=hashlib.sha256(encode_document(f).encode()).hexdigest()
        journal.save_forecast(f,digest,guard=GUARD)
        api.row["forecast_json"]="{}"
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                journal.restore(d)
            self.assertEqual(list(Path(d).rglob("forecast.json")),[])
        with self.assertRaises(ValueError):
            ShadowJournal("https://archive.example","same",write_token="same")
        read_only=ShadowJournal("https://archive.example","reader",opener=api)
        with self.assertRaises(ValueError):
            read_only.save_cycle(f["race_date"],{"mode":"SHADOW_RESEARCH_CYCLE","entries":[]})


if __name__=="__main__":
    unittest.main()
