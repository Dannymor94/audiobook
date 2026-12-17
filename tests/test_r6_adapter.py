import json
import tempfile
import unittest
import sys
import wave
from pathlib import Path
cloud = Path(__file__).resolve().parents[1] / "cloud" / "kaggle"
if cloud.is_dir():
    sys.path.insert(0, str(cloud))
import r6_plan as plan
import r6_run as runner
import r6_checkpoint as checkpoint

def item(n, carrier=None, locked=False):
    row = {"id": f"{n:04d}", "n": n, "source_hash": "a"*40, "input": "Тестовая фраза.",
           "carrier": carrier, "seed": 42, "token_cap": 100, "pause_after_ms": 350, "locked": locked}
    row["input_sha256"] = plan.digest(plan.canonical(row))
    return row

def source(rows):
    return plan.canonical({"schema":"kaggle-chapter-plan-v1", "section":plan.SECTION, "model":plan.MODEL,
        "model_revision":plan.REVISION, "reference_sha256":plan.WAV_SHA, "transcript_sha256":plan.TXT_SHA,
        "temperature":1.0, "language":"ru", "data_class":"private_author_material", "items":rows})

class Tests(unittest.TestCase):
    def test_select(self):
        rows = [item(1, "carrier"), item(2, locked=True)] + [item(n) for n in range(3, 25)]
        pilot = plan.select(source(rows))
        self.assertEqual(len(pilot["items"]), 12)
        self.assertEqual(pilot["items"], rows[2:14])
        self.assertEqual(plan.validate_pilot(pilot), rows[2:14])
    def test_oversize_source_row_is_skipped(self):
        rows = [item(1), item(2), item(3)]
        rows[0]["token_cap"] = 800
        rows[0].pop("input_sha256")
        rows[0]["input_sha256"] = plan.digest(plan.canonical(rows[0]))
        self.assertEqual(plan.select(source(rows))["items"], rows[1:])
    def test_hash_rejected(self):
        rows = [item(1), item(2)]
        rows[0]["input"] = "modified"
        with self.assertRaisesRegex(ValueError, "ITEM_SHA"):
            plan.select(source(rows))
    def test_budget(self):
        rows = [item(n) for n in range(1, 21)]
        for row in rows:
            row["token_cap"] = 500
            row.pop("input_sha256")
            row["input_sha256"] = plan.digest(plan.canonical(row))
        self.assertEqual(len(plan.select(source(rows))["items"]), 4)
    def test_resume_and_corrupt(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            root = path / "chunks"
            root.mkdir()
            wav = path / "test.wav"
            with wave.open(str(wav), "wb") as w:
                w.setparams((1,2,24000,0,"NONE","not compressed"))
                w.writeframes(b"\x01\x00"*120)
            key = checkpoint.identity("pin", {}, item(1))
            self.assertFalse(runner.finished(root, key))
            metrics = {"identity":key,"id":"0001","gpu":0,"frames":120,"generation_seconds":1}
            self.assertTrue(runner.publish_chunk(root,key,wav,metrics))
            self.assertTrue(runner.finished(root,key))
            self.assertFalse(runner.publish_chunk(root,key,wav,metrics))
            (root/key/(key+".wav")).write_bytes(b"bad")
            with self.assertRaises((ValueError, EOFError, wave.Error)):
                runner.finished(root,key)
    def test_profile_rejected(self):
        obj = json.loads(source([item(1), item(2)]))
        obj["reference_sha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "PLAN_PROFILE"):
            plan.select(plan.canonical(obj))

if __name__ == "__main__":
    unittest.main()
