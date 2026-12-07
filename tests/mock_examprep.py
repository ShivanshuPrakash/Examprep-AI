"""A tiny fake ExamPrep website server (same URLs as the real one) used by the tests and the demo."""
import io
from fastapi import FastAPI, Response
from pypdf import PdfWriter

def pdf_bytes(pages=1):
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=595, height=842)
    b = io.BytesIO(); w.write(b); return b.getvalue()

SUBJECT = {"id": "s1", "name": "Software Verification, Validation and Testing", "branch": "CSE", "semester": 7, "credits": 3,
           "units": {"I": "Review of Software Engineering, Verification, Validation, Test Cases",
                     "II": "Boundary Value Analysis, Equivalence Class Testing, Cyclomatic Complexity",
                     "III": "Object Oriented Testing, Web Testing",
                     "IV": "Software Testing Tools, Test Data Generation"}}
RES = [
    {"id": "p1", "subject_id": "s1", "kind": "paper", "title": "End Term Jan 2024", "exam_type": "end", "paper_year": 2024, "file_url": "http://localhost:10000/files/p1.pdf"},
    {"id": "p2", "subject_id": "s1", "kind": "paper", "title": "End Term Jun 2023", "exam_type": "end", "paper_year": 2023, "file_url": "http://localhost:10000/files/p2.pdf"},
    {"id": "p3", "subject_id": "s1", "kind": "paper", "title": "Mid Term Apr 2022", "exam_type": "mid", "paper_year": 2022, "file_url": "http://localhost:10000/files/p3.pdf"},
    {"id": "m1", "subject_id": "s1", "kind": "paper", "title": "Full Previous Years (all papers merged)", "exam_type": None, "paper_year": None, "file_url": "http://localhost:10000/files/m1.pdf"},
    {"id": "n1", "subject_id": "s1", "kind": "notes", "title": "Testing - Notes", "exam_type": None, "paper_year": None, "file_url": "http://localhost:10000/files/n1.pdf"},
]
app = FastAPI()
HITS = {"files": 0}

@app.get("/api/subjects")
def subjects(branch: str = "CSE", semester: int = 7):
    return [SUBJECT] if (branch, semester) == ("CSE", 7) else []

@app.get("/api/subjects/{sid}")
def subject(sid):
    if sid != "s1":
        return Response(status_code=404)
    return SUBJECT

@app.get("/api/subjects/{sid}/resources")
def resources(sid, kind: str = "paper"):
    return [r for r in RES if r["kind"] == kind] if sid == "s1" else []

@app.get("/files/{name}")
def files(name):
    HITS["files"] += 1
    if name == "bad.pdf":
        return Response(b"<html>error</html>", media_type="text/html")
    return Response(pdf_bytes(2), media_type="application/pdf")
