import collections, logging, time
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import config, engine, store
from . import examprep
from .examprep import SourceError
from .llm import BusyError, LLMError, get_llm

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="ExamPrep AI", docs_url=None, redoc_url=None)
STATIC = Path(__file__).resolve().parent.parent / "static"


# ------------------------------------------------------------ errors + limits
@app.exception_handler(SourceError)
async def _source_err(_, e):
    return JSONResponse({"error": str(e)}, status_code=502)

@app.exception_handler(LLMError)
async def _llm_err(_, e):
    return JSONResponse({"error": e.user_message}, status_code=429 if isinstance(e, BusyError) else 503)

_hits = collections.defaultdict(collections.deque)

def _ip(request: Request):
    return (request.headers.get("x-forwarded-for") or request.client.host or "?").split(",")[0].strip()

def limit(request: Request):
    ip = _ip(request)
    now = time.time()
    q = _hits[ip]
    while q and now - q[0] > 600:
        q.popleft()
    if len(q) >= config.RATE_PER_10MIN:
        raise HTTPException(429, "You are asking too fast. Please wait a few minutes and try again.")
    q.append(now)
    if store.count_today() > config.DAILY_LIMIT:
        raise HTTPException(429, "The AI has reached its daily limit. Please try again tomorrow.")

@app.exception_handler(HTTPException)
async def _http_err(_, e):
    return JSONResponse({"error": e.detail}, status_code=e.status_code)


# ------------------------------------------------------------ request models
class Base(BaseModel):
    paperId: str = Field(min_length=1, max_length=80)
    subjectId: str = Field(min_length=1, max_length=80)

class ChatIn(Base):
    message: str = Field(min_length=1, max_length=2000)
    history: list[dict] = []
    scope: str = "this"

class QuizIn(Base):
    n: int = 8
    unit: str = ""

class CardsIn(Base):
    n: int = 12

class ScopeIn(Base):
    scope: str = "this"

class CheckIn(Base):
    question: str = Field(min_length=3, max_length=1500)
    answer: str = Field(min_length=3, max_length=4000)

class PlanIn(Base):
    days: int = 7

def ctx_of(b: Base):
    return engine.build_ctx(b.subjectId, b.paperId)


# ------------------------------------------------------------ routes
@app.get("/health")
def health():
    return {"ok": True, "mode": config.LLM_MODE}

@app.get("/")
def home():
    return FileResponse(STATIC / "index.html")

@app.get("/diag")
def diag(_=Depends(limit)):
    """Safe self-check for the site owner: shows which Gemini models work. Never shows the key."""
    llm = get_llm()
    if hasattr(llm, "diagnose"):
        return llm.diagnose()
    return {"mode": "fake"}

@app.get("/api/usage")
def usage(request: Request):
    """How much of the allowance is used. Reading this never counts as an AI action."""
    now = time.time()
    q = _hits[_ip(request)]
    while q and now - q[0] > 600:
        q.popleft()
    day_used = store.peek_today()
    t = time.gmtime(now)
    to_midnight = 86400 - (t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec)      # the daily counter resets at 00:00 UTC
    return {"you_used": len(q), "you_limit": config.RATE_PER_10MIN,
            "you_resets_in": int(600 - (now - q[0])) if q else 0,
            "day_used": min(day_used, config.DAILY_LIMIT), "day_limit": config.DAILY_LIMIT,
            "day_resets_at": int(now + to_midnight)}

@app.get("/config.json")
def public_config():
    return {"site": config.SITE_URL}

@app.get("/api/catalog/subjects")
def catalog_subjects(branch: str = "CSE", semester: int = 7, _=Depends(limit)):
    if branch not in ("CSE", "IT", "ECE", "EEE") or not 1 <= semester <= 8:
        raise HTTPException(400, "Choose a valid branch and semester.")
    return {"subjects": examprep.list_subjects(branch, semester)}

@app.get("/api/catalog/papers")
def catalog_papers(subjectId: str, _=Depends(limit)):
    if not subjectId or len(subjectId) > 80:
        raise HTTPException(400, "Missing subject.")
    out = []
    for kind in ("paper", "notes"):
        for r in examprep.list_resources(subjectId, kind):
            out.append({"id": r["id"], "kind": kind, "title": r.get("title"), "year": r.get("paper_year"),
                        "exam_type": r.get("exam_type"), "merged": examprep.is_merged(r)})
    out.sort(key=lambda x: (x["kind"] != "paper", not x["merged"], str(x["title"])))
    return {"items": out}

@app.post("/api/session")
def session(b: Base, _=Depends(limit)):
    c = ctx_of(b)
    engine.file_uri(c.doc)                         # load the paper into the AI memory now, so the first question is fast
    s = c.subject
    return {"subject": {k: s.get(k) for k in ("id", "name", "branch", "semester", "credits", "units")},
            "doc": {k: c.doc.get(k) for k in ("id", "title", "kind", "paper_year", "exam_type")},
            "papers": [{"id": p["id"], "title": p.get("title"), "year": p.get("paper_year")} for p in c.papers],
            "is_merged": bool(c.doc.get("title", "").lower().startswith("full previous"))}

@app.post("/api/chat")
def chat(b: ChatIn, _=Depends(limit)):
    return engine.chat(ctx_of(b), b.message, b.history, b.scope)

@app.post("/api/summary")
def summary(b: Base, _=Depends(limit)):
    return {"text": engine.summary(ctx_of(b))}

@app.post("/api/quiz")
def quiz(b: QuizIn, _=Depends(limit)):
    return {"questions": engine.quiz(ctx_of(b), b.n, b.unit)}

@app.post("/api/flashcards")
def flashcards(b: CardsIn, _=Depends(limit)):
    return {"cards": engine.flashcards(ctx_of(b), b.n)}

@app.post("/api/heatmap")
def heatmap(b: ScopeIn, _=Depends(limit)):
    return engine.heatmap(ctx_of(b), b.scope)

@app.post("/api/questions")
def questions(b: Base, _=Depends(limit)):
    c = ctx_of(b)
    return {"questions": engine.extract(c.subject, c.doc)}

@app.post("/api/predict")
def predict(b: Base, _=Depends(limit)):
    return engine.predict(ctx_of(b))

@app.post("/api/mock")
def mock(b: Base, _=Depends(limit)):
    return {"text": engine.mock_paper(ctx_of(b))}

@app.post("/api/check")
def check(b: CheckIn, _=Depends(limit)):
    return engine.check_answer(ctx_of(b), b.question, b.answer)

@app.post("/api/plan")
def plan(b: PlanIn, _=Depends(limit)):
    return {"text": engine.study_plan(ctx_of(b), b.days)}

app.mount("/static", StaticFiles(directory=STATIC), name="static")
