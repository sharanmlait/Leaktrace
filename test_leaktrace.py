"""Run: python test_leaktrace.py  (end-to-end check of the engine and the web app)"""
import io, os, random, re, tempfile
os.environ["LEAKTRACE_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
import core, app as appmod

TEMPLATE = open("sample_paper.txt", encoding="utf-8").read()


def retype(text, rng):
    """Simulate a leaker: lowercase, flatten lines, add typos, drop the last third."""
    t = re.sub(r"\s+", " ", text.lower())[: int(len(text) * 0.7)]
    t = list(t)
    for _ in range(6):
        i = rng.randrange(len(t))
        t[i] = rng.choice("abcdefghij")
    return "".join(t)


def test_engine():
    parts, slots = core.parse_template(TEMPLATE)
    words, d = core.make_codewords(slots, 40, seed=7)
    copies = [{"id": i, "copy_no": i, "roll": f"R{i}", "hall": "A", "seat": i, "code": w} for i, w in enumerate(words, 1)]
    rng, hits = random.Random(3), 0
    for target in range(1, 41):
        leaked = retype(core.render(parts, slots, words[target - 1]), rng)
        obs, _ = core.read_slots(parts, slots, leaked)
        res = core.identify(obs, copies)
        hits += res["ranking"][0]["copy"]["copy_no"] == target
    print(f"engine: {hits}/40 retyped leaks traced to the right copy (min distance {d})")
    assert hits >= 36


def test_web():
    c = appmod.app.test_client()
    csv_bytes = open("sample_students.csv", "rb").read()
    r = c.post("/exams", data={"title": "T", "template": TEMPLATE, "students": (io.BytesIO(csv_bytes), "s.csv")},
               content_type="multipart/form-data")
    assert r.status_code == 302, r.data
    assert c.get("/exams/1").status_code == 200
    assert c.get("/exams/1/copy/5.pdf").data[:4] == b"%PDF"
    assert c.get("/exams/1/zip").data[:2] == b"PK"
    exam = {"template": TEMPLATE}
    parts, slots = core.parse_template(TEMPLATE)
    import json, sqlite3
    row = sqlite3.connect(os.environ["LEAKTRACE_DB"]).execute("SELECT code, roll FROM copies WHERE id=17").fetchone()
    leaked = re.sub(r"\s+", " ", core.render(parts, slots, json.loads(row[0])).lower())
    r = c.post("/exams/1/analyze", data={"text": leaked}, follow_redirects=True)
    assert r.status_code == 200 and row[1].encode() in r.data and b"Strong match" in r.data
    print("web: create, PDF, ZIP, analyze and report all work")


if __name__ == "__main__":
    test_engine(); test_web(); print("ALL TESTS PASSED")
