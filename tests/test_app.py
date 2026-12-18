import array, sqlite3, sys, tempfile, unittest
from pathlib import Path
R = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(R / "app"), str(R / "build")]
import retrieval
from index import Page, chunks, pick
from retrieval import DIMS, VB, Index, fts_query, pack
import server
from verify import check
from pdf_sections import canning_tables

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

SNAKE = "FIRST AID FOR A SNAKEBITE. Keep the casualty still and calm. Do not apply ice to the bite. Wash the wound with soap and water for 5 minutes. At 5,000 feet boil for three minutes."
class Guards(unittest.TestCase):
    def one(self, line, src=SNAKE): return check(line, {1: src})[0]
    def test_supported_line_passes_with_its_quote(self):
        r = self.one("1. Wash the wound with soap and water for five minutes [1]."); self.assertTrue(r["ok"], r); self.assertIn("soap and water", r["quote"])
    def test_wrong_number_fails(self): self.assertIn("number", self.one("Wash the wound with soap and water for 20 minutes [1].")["why"])
    def test_made_up_advice_fails(self): self.assertEqual(self.one("Suck out the venom and apply a tourniquet above the elbow [1].")["why"], "source does not say this")
    def test_opposite_of_a_warning_fails(self): self.assertEqual(self.one("Apply ice to the bite [1].")["why"], "source warns against this")
    def test_repeating_the_warning_passes(self): self.assertTrue(self.one("Do not apply ice to the bite [1].")["ok"])
    def test_no_or_invented_citation_fails(self): self.assertFalse(self.one("Keep the casualty calm.")["ok"]); self.assertFalse(self.one("Keep the casualty calm [9].")["ok"])
    def test_plain_condition_is_not_a_warning(self): self.assertTrue(self.one("Boil water for one minute [1].", "If you don’t have safe bottled water, boil water for one minute. Do not use scented bleach.")["ok"])
    def test_swapped_plant_name_fails(self): self.assertEqual(check("Water hemlock has smooth hollow stems [1].", {1: "Poison hemlock has smooth hollow stems and grows near water."}, "tell water hemlock from wild carrot")[0]["why"], "source is about something else")
    def test_one_bad_sentence_does_not_sink_the_rest(self): self.assertEqual([r["ok"] for r in check("1. Keep the casualty calm [1]. Suck out the venom quickly [1]. Wash the wound with soap [1].", {1: SNAKE})], [True, False, True])
    def test_added_risky_word_fails(self): self.assertIn("ice", self.one("Cool the casualty's wound with ice [1].", "Cool the wound with cool water. Keep the casualty calm.")["why"])
    def test_pint_jars_wording_is_fine(self): self.assertTrue(check("Process pint jars of snap beans for 20 minutes [1].", {1: "USDA process times for Snap Beans. Pints: process 20 minutes."}, "How long do I process pint jars of snap beans")[0]["ok"])
    def test_repeats_are_dropped_quietly(self): r = check("Flowers are edible [1].\nFlowers are edible [2].", {1: "Flowers are edible.", 2: "Flowers are edible."}); self.assertEqual([x.get("repeat", False) for x in r], [False, True])
    def test_warning_line_must_be_a_warning_in_its_source(self): self.assertEqual(self.one("Do not use ice to cool the burning skin [1].", "Cool the burning skin with ice or water.")["why"], "the cited source says the opposite")
    def test_other_source_warning_removes_line(self): self.assertEqual(check("Cool the burning skin with ice or water [2].", {1: "Clean the burn with water, avoiding ice to prevent further skin damage.", 2: "Cool the burning skin with ice or water."})[0]["why"], "another source on the drive warns against this")
    def test_number_formats_match(self): self.assertTrue(self.one("At 5000 feet, boil for 3 minutes [1].")["ok"])
    def test_canning_table_becomes_sentences(self):
        t = "Recommended process time for Snap and Italian Beans in a weighted-gauge pressure canner Canner Pressure (PSI) at Altitudes of Style of Pack Jar Size Process Time 0– 1,000 ft Above 1,000 ft Pints 20 min 10 lb 15 lb Hot Quarts 25 10 15"
        self.assertEqual(canning_tables(t)[0][1].split("\n")[1], "In a weighted-gauge pressure canner: Pints: process 20 minutes, at 10 lb pressure (0–1,000 ft), 15 lb pressure (above 1,000 ft). Quarts: process 25 minutes, at 10 lb pressure (0–1,000 ft), 15 lb pressure (above 1,000 ft).")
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
