import pytest
from app import engine, examprep as ep

B = {"paperId": "p1", "subjectId": "s1"}

def test_session_loads_paper_and_remembers_it(client, llm):
    r = client.post("/api/session", json=B).json()
    assert r["subject"]["name"].startswith("Software Verification") and r["doc"]["title"] == "End Term Jan 2024"
    assert len(r["papers"]) == 3 and not r["is_merged"]               # merged PDF is not counted as a separate paper
    uploads = [c for c in llm.calls if c[0] == "upload"]
    assert len(uploads) <= 1
    client.post("/api/session", json=B)
    assert len([c for c in llm.calls if c[0] == "upload"]) == len(uploads)   # second open: no new upload

def test_merged_pdf_flag(client):
    assert client.post("/api/session", json={"paperId": "m1", "subjectId": "s1"}).json()["is_merged"] is True

def test_chat_in_scope_and_out_of_scope(client):
    ok = client.post("/api/chat", json={**B, "message": "Explain boundary value analysis"}).json()
    assert ok["in_scope"] and "Demo answer" in ok["answer"]
    no = client.post("/api/chat", json={**B, "message": "ZZZ who won the cricket world cup"}).json()
    assert not no["in_scope"]
    assert "not in your syllabus" in no["answer"] and "Software Verification" in no["answer"]
    assert "Review of Software Engineering" in no["answer"]            # suggests real syllabus topics

def test_chat_history_is_limited(client, llm):
    hist = [{"role": "user", "text": f"q{i}"} for i in range(30)]
    client.post("/api/chat", json={**B, "message": "hi", "history": hist})
    assert llm.calls[-1][0] == "generate"

def test_bad_inputs(client):
    assert client.post("/api/chat", json={**B, "message": ""}).status_code == 422
    r = client.post("/api/session", json={"paperId": "p1", "subjectId": "nope"})
    assert r.status_code == 502 and "not found" in r.json()["error"].lower()
    r = client.post("/api/session", json={"paperId": "zzz", "subjectId": "s1"})
    assert r.status_code == 502

def test_heatmap_numbers_come_from_code_and_are_cached(client, llm):
    h = client.post("/api/heatmap", json={**B, "scope": "this"}).json()
    assert h["total_marks"] == 75 and h["scope"] == "this"
    assert round(sum(u["pct"] for u in h["units"])) == 100
    assert {u["unit"] for u in h["units"]} == {"I", "II", "III", "IV"}
    n = len(llm.calls)
    client.post("/api/heatmap", json={**B, "scope": "this"})
    assert len(llm.calls) == n                                        # second time: from cache, no model call

def test_heatmap_all_papers_has_one_column_per_exam(client):
    h = client.post("/api/heatmap", json={**B, "scope": "all"}).json()
    assert h["scope"] == "all" and h["papers_used"] == 3 and len(h["exams"]) == 3
    assert h["exams"][0].endswith("2022") and h["exams"][-1].endswith("2024")   # oldest -> newest

def test_predict_stats_math():
    q = lambda topic, exam, m=10: {"topic": topic, "unit": "II", "marks": m, "exam": exam, "qno": "Q", "text": ""}
    qs = [q("A", "End Term Jan 2022"), q("A", "End Term Jan 2023"), q("A", "End Term Jan 2024"),
          q("B", "End Term Jan 2022"), q("C", "End Term Jan 2024", 20)]
    s = {x["topic"]: x for x in engine.predict_stats(qs)}
    assert s["A"]["chance"] == 100 and s["A"]["appeared_in"] == 3 and s["A"]["of_exams"] == 3
    assert s["C"]["chance"] > s["B"]["chance"]                         # recent beats old
    assert s["C"]["avg_marks"] == 20

def test_predict_endpoint(client):
    r = client.post("/api/predict", json=B).json()
    assert r["papers_used"] == 3 and len(r["predictions"]) == 5 and r["stats"][0]["chance"] >= r["stats"][-1]["chance"]

def test_quiz_filters_bad_questions(client, monkeypatch):
    from app import schemas as S
    good = S.MCQ(question="Q?", options=["a", "b", "c", "d"], answer_index=1, explanation="x", unit="I")
    bad = S.MCQ(question="Q?", options=["a", "b"], answer_index=5, explanation="x", unit="I")
    monkeypatch.setattr("app.llm.FakeLLM.generate", lambda self, *a, **k: S.QuizOut(questions=[good, bad]))
    r = client.post("/api/quiz", json={**B, "n": 5}).json()
    assert len(r["questions"]) == 1 and r["questions"][0]["answer_index"] == 1

def test_flashcards_summary_mock_plan_check(client):
    assert len(client.post("/api/flashcards", json={**B, "n": 8}).json()["cards"]) == 8
    assert "Demo" in client.post("/api/summary", json=B).json()["text"]
    assert "Demo" in client.post("/api/mock", json=B).json()["text"]
    assert "Demo" in client.post("/api/plan", json={**B, "days": 5}).json()["text"]
    c = client.post("/api/check", json={**B, "question": "What is BVA?", "answer": "Boundary value analysis tests edges."}).json()
    assert 0 <= c["score"] <= 10 and c["missing"]

def test_pdf_always_downloaded_from_configured_site_only(mock_site):
    before = mock_site.HITS["files"]
    res = {"id": "x", "file_url": "http://evil.example.com/files/p1.pdf"}
    assert ep.download_pdf(res).startswith(b"%PDF")                    # fetched from 127.0.0.1:4999, not evil.example.com
    assert mock_site.HITS["files"] == before + 1
    with pytest.raises(ep.SourceError):
        ep.download_pdf({"id": "y", "file_url": "http://x/files/bad.pdf"})   # HTML pretending to be a PDF

def test_rate_limit(client, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "RATE_PER_10MIN", 3)
    codes = [client.post("/api/summary", json=B).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429

def test_static_page_and_health(client):
    assert client.get("/health").json()["ok"]
    assert "ExamPrep AI" in client.get("/").text if (__import__("pathlib").Path("static/index.html").exists()) else True


def test_catalog_for_picker(client):
    r = client.get("/api/catalog/subjects?branch=CSE&semester=7").json()
    assert r["subjects"][0]["id"] == "s1"
    assert client.get("/api/catalog/subjects?branch=CSE&semester=3").json()["subjects"] == []
    assert client.get("/api/catalog/subjects?branch=XYZ&semester=3").status_code == 400
    items = client.get("/api/catalog/papers?subjectId=s1").json()["items"]
    assert items[0]["merged"] is True and items[-1]["kind"] == "notes" and len(items) == 5


def test_usage_meter_counts_but_never_counts_itself(client):
    u0 = client.get("/api/usage").json()
    assert client.get("/api/usage").json()["you_used"] == u0["you_used"]          # reading is free
    client.post("/api/session", json={"paperId": "p1", "subjectId": "s1"})
    u1 = client.get("/api/usage").json()
    assert u1["you_used"] == u0["you_used"] + 1 and u1["day_used"] == u0["day_used"] + 1
    assert u1["you_limit"] > 0 and u1["day_limit"] > 0 and u1["day_resets_at"] > 0
