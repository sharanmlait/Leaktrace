"""LeakTrace core: wording fingerprints, codewords, copy rendering, leak matching."""
import io, re, random
from rapidfuzz import fuzz

SLOT = re.compile(r"\{([^{}|]+(?:\|[^{}|]+)+)\}")


def parse_template(text):
    """'Q1. {Find|Calculate} x' -> parts (literal text) and slots (option lists)."""
    parts, slots, pos = [], [], 0
    for m in SLOT.finditer(text):
        parts.append(text[pos:m.start()])
        slots.append([o.strip() for o in m.group(1).split("|")])
        pos = m.end()
    parts.append(text[pos:])
    return parts, slots


def validate(slots, students):
    """Return a list of problems the teacher must fix before copies are made."""
    problems = []
    if len(slots) < 8:
        problems.append(f"Only {len(slots)} variant slots found. Use at least 8 (12+ is better).")
    for i, opts in enumerate(slots, 1):
        low = [o.lower() for o in opts]
        if len(set(low)) < len(low):
            problems.append(f"Slot {i} has duplicate options.")
        if any(a != b and a in b for a in low for b in low):
            problems.append(f"Slot {i}: one option is contained inside another ({' | '.join(opts)}).")
    if students < 2:
        problems.append("Add at least 2 students.")
    return problems


def hamming(a, b):
    return sum(x != y for x, y in zip(a, b))


def make_codewords(slots, n, seed=None):
    """One codeword per student; every pair differs in >= d positions, so a leak
    can still be traced after some slots are lost or misread."""
    rng, sizes = random.Random(seed), [len(s) for s in slots]
    d = max(1, len(sizes) // 3)
    while d >= 1:
        words, tries = [], 0
        while len(words) < n and tries < 30000:
            tries += 1
            w = [rng.randrange(q) for q in sizes]
            if all(hamming(w, x) >= d for x in words):
                words.append(w)
        if len(words) == n:
            return words, d
        d -= 1
    raise ValueError("Not enough slots/options for this many students. Add more variant slots.")


def render(parts, slots, code):
    out = parts[0]
    for i, c in enumerate(code):
        out += slots[i][c] + parts[i + 1]
    return out


def norm(s):
    return re.sub(r"\s+", " ", s.lower()).strip()


def read_slots(parts, slots, leaked, ctx=12, min_score=70, margin=5):
    """Decide which option each slot shows in the leaked text. Compares each option
    *with its surrounding words* (fuzzy, so typos/OCR errors are tolerated).
    A slot that cannot be read is an 'erasure' (None), not a guess."""
    leaked, obs, detail = norm(leaked), [], []
    for i, opts in enumerate(slots):
        left, right = parts[i][-ctx:], parts[i + 1][:ctx]
        scores = [fuzz.partial_ratio(norm(left + o + right), leaked) for o in opts]
        order = sorted(range(len(opts)), key=lambda k: -scores[k])
        best, second = scores[order[0]], scores[order[1]]
        pick = order[0] if best >= min_score and best - second >= margin else None
        obs.append(pick)
        detail.append({"slot": i + 1, "options": opts, "pick": pick,
                       "scores": [round(s) for s in scores]})
    return obs, detail


def identify(obs, copies, min_known=4):
    """Rank copies by how many readable slots they disagree on."""
    known = [i for i, o in enumerate(obs) if o is not None]
    ranking = []
    for c in copies:
        agree = sum(obs[i] == c["code"][i] for i in known)
        ranking.append({"copy": {k: v for k, v in c.items() if k != "code"},
                        "agree": agree, "mismatch": len(known) - agree})
    ranking.sort(key=lambda r: r["mismatch"])
    if len(known) < min_known or not ranking:
        verdict = "insufficient"
    else:
        best = ranking[0]["mismatch"]
        second = ranking[1]["mismatch"] if len(ranking) > 1 else 99
        verdict = ("strong" if best <= 1 and second - best >= 2
                   else "possible" if second > best else "ambiguous")
    return {"known": len(known), "total": len(obs), "verdict": verdict, "ranking": ranking[:5]}


def make_pdf(title, header, text):
    from xml.sax.saxutils import escape
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    buf, st = io.BytesIO(), getSampleStyleSheet()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=56, rightMargin=56, topMargin=56, bottomMargin=56)
    story = [Paragraph(escape(title), st["Title"]), Paragraph(escape(header), st["Normal"]), Spacer(1, 14)]
    for block in re.split(r"\n\s*\n", text.strip()):
        story += [Paragraph(escape(block).replace("\n", "<br/>"), st["BodyText"]), Spacer(1, 8)]
    doc.build(story)
    return buf.getvalue()


def ocr_image(stream):
    try:
        import pytesseract
        from PIL import Image, ImageOps
    except ImportError:
        raise RuntimeError("Photo OCR needs: pip install pytesseract pillow, plus the Tesseract program. "
                           "Until then, paste the leaked text instead.")
    img = ImageOps.autocontrast(Image.open(stream).convert("L"))
    if img.width < 1600:
        img = img.resize((img.width * 2, img.height * 2))
    return pytesseract.image_to_string(img)
