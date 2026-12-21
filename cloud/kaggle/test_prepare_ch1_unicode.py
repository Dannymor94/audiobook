"""Public synthetic tests: fabricated text/IDs only."""
import copy,json,unittest
from unittest.mock import patch
import prepare_ch1_unicode as p

class TestPrep(unittest.TestCase):
    def item(self,text="Пример слова."):
        d={"id":"0001","n":1,"source_hash":"a"*40,"input":text,"seed":7,"token_cap":90,
           "pause_after_ms":400,"carrier":None,"locked":False,"source_anchor":{"x":1}}
        d["input_sha256"]=p.sha(p.encode(d));return d
    def rows(self):
        return [{"chunk_id":"0001","chunk_hash":"a"*40,"chunk_start":0,"chunk_end":6,
                 "word":"Пример","status":"auto","target":"Приме́р","decision":"existing_map"},
                {"chunk_id":"0001","chunk_hash":"a"*40,"chunk_start":7,"chunk_end":12,
                 "word":"слова","status":"auto","target":"слова́","decision":"existing_map"}]
    def test_exact(self):
        d=self.item("ПримЕр слова.");out,audit=p.transform(d,self.rows())
        self.assertEqual(out["input"],"Приме́р слова́.")
        self.assertEqual(audit["applied"],2)
        self.assertEqual(audit["unlinked_multivowel"],0)
        self.assertEqual({k:v for k,v in out.items() if k not in ("input","input_sha256")},
                        {k:v for k,v in d.items() if k not in ("input","input_sha256")})
        pin=out.pop("input_sha256");self.assertEqual(pin,p.sha(p.encode(out)))
    def test_shift(self):
        with self.assertRaisesRegex(ValueError,"SOURCE_SPAN"):p.transform(self.item(" Пример слова."),self.rows())
    def test_wrong_word(self):
        with self.assertRaisesRegex(ValueError,"SOURCE_SPAN"):p.transform(self.item("Приказ слова."),self.rows())
    def test_no_substring(self):
        with self.assertRaisesRegex(ValueError,"SOURCE_SPAN"):p.transform(self.item("Примераслова."),self.rows())
    def test_hash(self):
        rs=self.rows();rs[0]["chunk_hash"]="b"*40
        with self.assertRaisesRegex(ValueError,"CHUNK_HASH"):p.transform(self.item(),rs)
    def test_acute_review(self):
        with self.assertRaisesRegex(ValueError,"PREEXISTING_ACUTE"):p.transform(self.item("Приме́р слова."),self.rows())
    def test_unlinked(self):
        _,a=p.transform(self.item("Пример слова. Другие."),self.rows())
        self.assertEqual(a["unlinked_multivowel"],1)
    def test_unresolved(self):
        rs=self.rows();rs[1]["target"]=None
        out,a=p.transform(self.item(),rs)
        self.assertEqual(out["input"],"Приме́р слова.");self.assertEqual(a["unresolved"],1)
    def test_no_letter_change(self):
        for v in ("Прика́з","Приме́рр","Прим́ер","П́ример"):
            with self.assertRaises(ValueError):p.validate_target(v,"Пример")
    def test_yo(self):
        p.validate_target("Подъём","Подъем")
        with self.assertRaises(ValueError):p.validate_target("Подъëм","Подъем")
    def test_existing_yo_not_removed(self):
        r={"chunk_hash":"a"*40,"chunk_start":0,"chunk_end":6,"word":"Подъем","target":"Подъе́м","decision":"existing_map"}
        with self.assertRaisesRegex(ValueError,"SOURCE_SPAN"):p.transform(self.item("Подъём."),[r])
    def test_acronym(self):
        with self.assertRaisesRegex(ValueError,"SOURCE_SPAN"):p.transform(self.item("ПРИМЕР слова."),self.rows())
    def test_ambiguous_marker(self):
        with self.assertRaisesRegex(ValueError,"SOURCE_SPAN"):p.transform(self.item("ПрИМер слова."),self.rows())
    def test_pins(self):
        with self.assertRaisesRegex(ValueError,"OVERLAY_SHA"):p.load_overlay(b"{}")
        with self.assertRaisesRegex(ValueError,"SOURCE_PLAN_SHA"):p.validate_plan(b"{}",True)
    def test_flags(self):
        item=self.item();item["carrier"]="tail";item["locked"]=True;item["token_cap"]=513
        obj={"items":[item],**p.PROFILE,"language":"ru"}
        with patch.object(p,"validate_plan",return_value=obj),patch.object(p,"load_overlay",return_value=({},{"0001":self.rows()})):
            payload,report=p.prepare(b"raw",b"overlay")
        self.assertFalse(payload["render_authorized"]);self.assertEqual(report["rows_requiring_review"],1)
        self.assertEqual(set(payload["rows"][0]["flags"]),{"CARRIER_TRIM_REQUIRED","LOCKED_TAKE_REQUIRED","CAP_REVIEW_REQUIRED"})
    def test_failed_alignment_keeps_original(self):
        item=self.item(" Пример слова.")
        with patch.object(p,"validate_plan",return_value={"items":[item],**p.PROFILE,"language":"ru"}),patch.object(p,"load_overlay",return_value=({},{"0001":self.rows()})):
            payload,report=p.prepare(b"a",b"b")
        self.assertIsNone(payload["rows"][0]["candidate"]);self.assertEqual(payload["rows"][0]["original"],item)
        self.assertEqual(report["candidate_rows"],0)
if __name__=="__main__":unittest.main()
