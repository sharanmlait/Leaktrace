# LeakTrace

Trace a leaked exam paper back to the exact copy and student, even if the leaker retypes it.

## How it works
1. The teacher writes the paper once and marks interchangeable wordings as `{Find|Calculate}`.
2. LeakTrace gives each student a unique combination of wordings (a hidden fingerprint). Any two
   codewords differ in at least `d` slots (a Hamming-distance code), so tracing still works when
   some slots are lost, retyped or misread.
3. Each student gets a PDF that looks identical to the others.
4. When a leak appears, paste its text (or upload a photo, with OCR) and LeakTrace reads which
   wording appears in every slot, using fuzzy matching, and ranks the copies.
5. The verdict is strong, possible, ambiguous or insufficient. Unreadable slots count as
   "unknown", never as guesses. Optional email alert on a match.

## Run it
    pip install -r requirements.txt
    python test_leaktrace.py      # optional self-test
    python app.py                 # open http://127.0.0.1:5000

Photo OCR is optional: install the Tesseract program plus `pip install pytesseract`.
Email alerts are optional: set SMTP_HOST, SMTP_USER, SMTP_PASS and ALERT_TO.
Set SECRET_KEY before any real deployment.

## Files
- `core.py`   fingerprints, codewords, matching, PDF and OCR
- `app.py`    Flask web app and SQLite storage
- `templates/` pages; `sample_paper.txt` and `sample_students.csv` for a demo

## Honest limits
- Several students comparing and merging papers (collusion) blurs the fingerprint.
- A short partial leak gives a less certain match, so the confidence is always shown.
- Every wording variant must be equally easy. Review variants before printing.
- Results are evidence for an investigation, not proof. A person must review them.
