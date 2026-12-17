import hashlib, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "build"))
import fetch

class FetchTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.d = Path(self.t.name)
        self.src = self.d / "src.bin"; self.src.write_bytes(b"hello")
        self.e = {"id": "x", "dest": "a/x.bin", "url": self.src.as_uri(), "size": 5,
                  "sha256": hashlib.sha256(b"hello").hexdigest()}
    def tearDown(self): self.t.cleanup()
    def test_good_file_lands(self):
        self.assertEqual(fetch.fetch(self.e, self.d / "s").read_bytes(), b"hello")
    def test_bad_hash_leaves_nothing(self):
        self.e["sha256"] = "0" * 64
        with self.assertRaises(ValueError): fetch.fetch(self.e, self.d / "s")
        self.assertEqual([p for p in (self.d / "s").rglob("*") if p.is_file()], [])
    def test_corrupt_existing_file_is_caught(self):
        p = fetch.fetch(self.e, self.d / "s"); p.write_bytes(b"jello")
        with self.assertRaises(ValueError): fetch.fetch(self.e, self.d / "s")

if __name__ == "__main__": unittest.main()
