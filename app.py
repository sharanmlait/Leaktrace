import csv, io, json, os, smtplib, sqlite3, zipfile
from email.message import EmailMessage
from flask import Flask, g, render_template, request, redirect, url_for, flash, send_file, abort
import core

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
DB = os.environ.get("LEAKTRACE_DB", "leaktrace.db")
SCHEMA = """
CREATE TABLE IF NOT EXISTS exams(id INTEGER PRIMARY KEY, title TEXT, template TEXT, min_dist INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS copies(id INTEGER PRIMARY KEY, exam_id INTEGER, copy_no INTEGER, name TEXT, roll TEXT, hall TEXT, seat TEXT, code TEXT);
CREATE TABLE IF NOT EXISTS leaks(id INTEGER PRIMARY KEY, exam_id INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP, source TEXT, leaked_text TEXT, result TEXT);
"""


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
        g.db.executescript(SCHEMA)
    return g.db


@app.teardown_appcontext
def close_db(_):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def notify(subject, body):
    """Optional email alert. Set SMTP_HOST, SMTP_USER, SMTP_PASS, ALERT_TO to enable."""
    host, to = os.environ.get("SMTP_HOST"), os.environ.get("ALERT_TO")
    if not (host and to):
        return
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, os.environ.get("SMTP_USER", "leaktrace"), to
    msg.set_content(body)
    try:
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", 587))) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
            s.send_message(msg)
    except Exception as e:  # alerts must never break tracing
        app.logger.warning("Email alert failed: %s", e)


def get_exam(eid):
    exam = db().execute("SELECT * FROM exams WHERE id=?", (eid,)).fetchone()
    return exam or abort(404)


def copy_text(exam, copy):
    parts, slots = core.parse_template(exam["template"])
    return core.render(parts, slots, json.loads(copy["code"]))


def copy_pdf(exam, copy):
    header = f"Hall {copy['hall']}  |  Seat {copy['seat']}  |  Copy {copy['copy_no']}"
    return core.make_pdf(exam["title"], header, copy_text(exam, copy))


@app.get("/")
def index():
    exams = db().execute("SELECT e.*, (SELECT COUNT(*) FROM copies WHERE exam_id=e.id) n "
                         "FROM exams e ORDER BY id DESC").fetchall()
    sample = open("sample_paper.txt", encoding="utf-8").read() if os.path.exists("sample_paper.txt") else ""
    return render_template("index.html", exams=exams, sample=sample)


@app.get("/sample/students.csv")
def sample_students():
    return send_file("sample_students.csv", as_attachment=True)


@app.post("/exams")
def create_exam():
    title, template = request.form["title"].strip(), request.form["template"].strip()
    f = request.files.get("students")
    if not (title and template and f and f.filename):
        flash("Enter a title, the paper text and a student CSV.")
        return redirect(url_for("index"))
    rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            for r in csv.DictReader(io.StringIO(f.read().decode("utf-8-sig")))]
    rows = [r for r in rows if r.get("roll")]
    parts, slots = core.parse_template(template)
    problems = core.validate(slots, len(rows))
    if problems:
        for p in problems:
            flash(p)
        return redirect(url_for("index"))
    try:
        words, dist = core.make_codewords(slots, len(rows))
    except ValueError as e:
        flash(str(e))
        return redirect(url_for("index"))
    c = db()
    eid = c.execute("INSERT INTO exams(title,template,min_dist) VALUES(?,?,?)", (title, template, dist)).lastrowid
    for n, (r, w) in enumerate(zip(rows, words), 1):
        c.execute("INSERT INTO copies(exam_id,copy_no,name,roll,hall,seat,code) VALUES(?,?,?,?,?,?,?)",
                  (eid, n, r.get("name", ""), r["roll"], r.get("hall", ""), r.get("seat", ""), json.dumps(w)))
    c.commit()
    return redirect(url_for("exam_page", eid=eid))


@app.get("/exams/<int:eid>")
def exam_page(eid):
    exam = get_exam(eid)
    copies = db().execute("SELECT * FROM copies WHERE exam_id=? ORDER BY copy_no", (eid,)).fetchall()
    leaks = db().execute("SELECT * FROM leaks WHERE exam_id=? ORDER BY id DESC", (eid,)).fetchall()
    leaks = [dict(l, result=json.loads(l["result"])) for l in leaks]
    return render_template("exam.html", exam=exam, copies=copies, leaks=leaks,
                           nslots=len(core.parse_template(exam["template"])[1]))


@app.get("/exams/<int:eid>/copy/<int:cid>.pdf")
def download_copy(eid, cid):
    exam = get_exam(eid)
    copy = db().execute("SELECT * FROM copies WHERE id=? AND exam_id=?", (cid, eid)).fetchone() or abort(404)
    return send_file(io.BytesIO(copy_pdf(exam, copy)), mimetype="application/pdf",
                     download_name=f"copy_{copy['copy_no']:03d}.pdf")


@app.get("/exams/<int:eid>/zip")
def download_zip(eid):
    exam = get_exam(eid)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for c in db().execute("SELECT * FROM copies WHERE exam_id=? ORDER BY copy_no", (eid,)):
            z.writestr(f"copy_{c['copy_no']:03d}_seat_{c['hall']}{c['seat']}.pdf", copy_pdf(exam, c))
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", download_name=f"exam_{eid}_copies.zip", as_attachment=True)


@app.post("/exams/<int:eid>/analyze")
def analyze(eid):
    exam = get_exam(eid)
    text, source, photo = request.form.get("text", "").strip(), "pasted text", request.files.get("photo")
    if photo and photo.filename:
        try:
            text, source = core.ocr_image(photo.stream), f"photo: {photo.filename}"
        except RuntimeError as e:
            flash(str(e))
            return redirect(url_for("exam_page", eid=eid))
    if len(text) < 40:
        flash("Paste more of the leaked text, or upload a clearer photo (at least a few lines).")
        return redirect(url_for("exam_page", eid=eid))
    parts, slots = core.parse_template(exam["template"])
    obs, detail = core.read_slots(parts, slots, text)
    copies = [{"id": c["id"], "copy_no": c["copy_no"], "name": c["name"], "roll": c["roll"],
               "hall": c["hall"], "seat": c["seat"], "code": json.loads(c["code"])}
              for c in db().execute("SELECT * FROM copies WHERE exam_id=?", (eid,))]
    result = core.identify(obs, copies)
    result["detail"] = detail
    lid = db().execute("INSERT INTO leaks(exam_id,source,leaked_text,result) VALUES(?,?,?,?)",
                       (eid, source, text, json.dumps(result))).lastrowid
    db().commit()
    if result["verdict"] in ("strong", "possible"):
        top = result["ranking"][0]["copy"]
        notify(f"LeakTrace: {exam['title']} leaked",
               f"{result['verdict'].title()} match: copy #{top['copy_no']}, roll {top['roll']}, "
               f"hall {top['hall']} seat {top['seat']}. Review: /leaks/{lid}")
    return redirect(url_for("leak_page", lid=lid))


@app.get("/leaks/<int:lid>")
def leak_page(lid):
    leak = db().execute("SELECT * FROM leaks WHERE id=?", (lid,)).fetchone() or abort(404)
    r = json.loads(leak["result"])
    top = db().execute("SELECT code FROM copies WHERE id=?", (r["ranking"][0]["copy"]["id"],)).fetchone() if r["ranking"] else None
    return render_template("leak.html", leak=leak, exam=get_exam(leak["exam_id"]), r=r,
                           top_code=json.loads(top["code"]) if top else None)


if __name__ == "__main__":
    app.run(debug=True)
