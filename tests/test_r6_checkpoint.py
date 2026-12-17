import importlib.util
import tempfile
import unittest
import wave
from pathlib import Path

spec = importlib.util.spec_from_file_location("r6_checkpoint", Path(__file__).resolve().parents[1] / "cloud/kaggle/r6_checkpoint.py")
r6 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r6)

class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / "source.wav"
        with wave.open(str(self.source), "wb") as w:
            w.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            w.writeframes(b"\x00\x00" * 240)
        self.key = r6.identity("plan", {"dtype": "fp16"}, {"id": "0001", "seed": 42})

    def test_resume(self):
        self.assertFalse(r6.verified(self.root, self.key))
        self.assertTrue(r6.save(self.root, self.key, self.source))
        self.assertTrue(r6.verified(self.root, self.key))
        self.assertFalse(r6.save(self.root, self.key, self.source))

    def test_corruption(self):
        r6.save(self.root, self.key, self.source)
        wav, _ = r6.paths(self.root, self.key)
        wav.write_bytes(b"bad")
        with self.assertRaises((ValueError, EOFError, wave.Error)):
            r6.verified(self.root, self.key)

    def test_interruption(self):
        wav, _ = r6.paths(self.root, self.key)
        wav.write_bytes(self.source.read_bytes())
        with self.assertRaisesRegex(ValueError, "INCOMPLETE_CHECKPOINT"):
            r6.save(self.root, self.key, self.source)

    def test_changed_profile(self):
        r6.save(self.root, self.key, self.source)
        other = r6.identity("plan", {"dtype": "fp32"}, {"id": "0001", "seed": 42})
        self.assertFalse(r6.verified(self.root, other))

    def test_partition(self):
        items = [{"id": str(i), "input": "test"} for i in range(12)]
        a, b = r6.partition(items)
        self.assertEqual(len(a), 6)
        self.assertEqual(len(b), 6)
        self.assertEqual([x for pair in zip(a,b) for x in pair], items)
        with self.assertRaises(ValueError):
            r6.partition(items + items[:1])
        with self.assertRaises(ValueError):
            r6.partition([items[0], items[0]])

if __name__ == "__main__":
    unittest.main()
