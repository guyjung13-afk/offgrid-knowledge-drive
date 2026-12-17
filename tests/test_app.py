import array, sqlite3, sys, tempfile, unittest
from pathlib import Path
R = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(R / "app"), str(R / "build")]
import retrieval
from index import Page, chunks, pick
from retrieval import DIMS, VB, Index, fts_query, pack
from server import check_citations, unsupported_numbers

class Text(unittest.TestCase):
    def test_sections_skip_references_and_keep_text_after_dropped_void_tags(self):
        h = "<h2>Care</h2><p>" + "Press on the wound. " * 4 + "</p><nav><br>menu</nav><p>" + "Then bandage it. " * 4 + "</p><h2>References</h2><p>" + "Smith 1999. " * 9 + "</p>"
        s = Page.sections(h); self.assertEqual([x[0] for x in s], ["Care"]); self.assertIn("Then bandage", s[0][1]); self.assertNotIn("menu", s[0][1])
    def test_real_wikipedia_shape(self):
        h = '<html class="vector-feature-toc-pinned-clientpref-0"><head><title>x</title></head><body><div class="navbox"><p>nav<p>nav2</div><section><p>' + "A wound is an injury. " * 4 + '<sup>[1]</sup></p></section></body></html>'
        s = Page.sections(h); self.assertEqual(len(s), 1); self.assertNotIn("nav", s[0][1]); self.assertNotIn("[1]", s[0][1])
    def test_chunks_bounded_and_lossless(self):
        t = "word " * 900; c = chunks(t); self.assertTrue(all(len(x) <= 1000 for x in c)); self.assertEqual("".join("".join(c).split()), "".join(t.split()))
    def test_hostile_query_is_safe(self):
        self.assertEqual(fts_query('"; DROP TABLE -- *'), '"drop" OR "table"'); self.assertEqual(fts_query("???"), "")

class Pick(unittest.TestCase):
    def test_keeps_opening_and_key_sections_only(self):
        rows = [(i, i, s, "x") for i, s in enumerate(["", "", "", "History", "Treatment", "Society"])]
        self.assertEqual(pick("wikimed", rows), ([0, 1, 2, 4], [0, 1, 4])); self.assertEqual(pick("medical", rows)[0], list(range(6)))

class Cites(unittest.TestCase):
    def test_valid(self): self.assertEqual(check_citations("a [1]. b [2, 3].", 3), ([1, 2, 3], False))
    def test_invented_source_flagged(self): self.assertEqual(check_citations("a [7]", 3), ([], True))
    def test_none(self): self.assertEqual(check_citations("plain", 3), ([], False))

class Guards(unittest.TestCase):
    def test_made_up_number_is_flagged(self): self.assertEqual(unsupported_numbers("1. Process pints 70 minutes at 11 psi [4].", ["Pints 20 min 11 lb"]), ["70"])
    def test_thousands_and_steps_ignored(self): self.assertEqual(unsupported_numbers("2. Above 5000 feet, boil 3 minutes [1, 2].", ["above 5,000 feet boil for 3 minutes"]), [])
    def test_coverage_prefers_exact_subject(self): self.assertGreater(retrieval.coverage("treat a rattlesnake bite", "rattlesnake bite first aid"), retrieval.coverage("treat a rattlesnake bite", "insect bite, use ice"))

class Search(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); d = Path(self.t.name); db = sqlite3.connect(d / "library.sqlite")
        db.executescript("""CREATE TABLE docs(id INTEGER PRIMARY KEY, source TEXT, path TEXT, title TEXT, kind TEXT, category TEXT);
          CREATE TABLE chunks(id INTEGER PRIMARY KEY, doc INT, ord INT, page INT);
          CREATE VIRTUAL TABLE fts_man USING fts5(title, section, body, tokenize='porter unicode61'); CREATE VIRTUAL TABLE fts_enc USING fts5(title, section, body, tokenize='porter unicode61');
          INSERT INTO docs VALUES(1,'manuals','pdf/a b.pdf','First Aid','pdf','medical'),(2,'wm','Cattail','Cattail','zim','wikimed');
          INSERT INTO chunks VALUES(1,1,0,12),(2,2,0,NULL); 
          INSERT INTO fts_man(rowid,title,section,body) VALUES(1,'First Aid','','Apply pressure to the wound'); INSERT INTO fts_enc(rowid,title,section,body) VALUES(2,'Cattail','Uses','The roots are edible');"""); db.commit(); db.close()
        v = [[1.0] * DIMS, [-1.0] * DIMS]; (d / "vectors.bin").write_bytes(b"".join(pack(x).to_bytes(VB, "little") for x in v)); (d / "vector_ids.bin").write_bytes(array.array("I", [1, 2]).tobytes())
        self.i = Index(d); self.i.load_vectors()
    def tearDown(self): self.i.db().close(); self.t.cleanup()
    def test_keyword_and_links(self):
        p = self.i.browse("wounds")[0]; self.assertEqual(p["link"], "/library/pdf/a%20b.pdf#page=12")
        self.assertTrue(self.i.browse("edible")[0]["link"].endswith("/content/wm/Cattail"))
    def test_dense_finds_without_keywords(self):
        ps, best = self.i.search("zzz", [-1.0] * DIMS); self.assertEqual(ps[0]["title"], "Cattail"); self.assertEqual(best, 1.0)
    def test_context_follows_the_passage(self):
        db = sqlite3.connect(self.i.path / "library.sqlite"); db.executescript("INSERT INTO chunks VALUES(3,2,1,NULL); INSERT INTO fts_enc(rowid,title,section,body) VALUES(3,'Cattail','Uses','Boil them first');"); db.commit(); db.close()
        self.i.db().close(); del self.i._l.db; p = self.i.search("edible roots", chars=500)[0][0]; self.assertIn("Boil them first", p["context"])
    def test_empty(self): self.assertEqual(self.i.search("???")[0], [])

if __name__ == "__main__": unittest.main()
