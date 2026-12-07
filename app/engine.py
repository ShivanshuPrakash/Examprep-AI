"""All the study features. Numbers (weightage, probabilities) are computed here in code, not by the model."""
import hashlib, json, re, zlib
from . import examprep as ep, store, schemas as S
from .llm import get_llm, FileExpired, LLMError

MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
UNIT_ORDER = ["I", "II", "III", "IV", "V"]


# ---------------------------------------------------------------- context
class Ctx:
    def __init__(self, subject, doc, papers):
        self.subject, self.doc, self.papers = subject, doc, papers      # papers = individual (not merged) past papers

def build_ctx(subject_id, paper_id):
    subject = ep.get_subject(subject_id)
    doc = ep.find_resource(subject_id, paper_id)
    papers = [p for p in ep.list_resources(subject_id, "paper") if not ep.is_merged(p)]
    return Ctx(subject, doc, papers)

def sig(res):
    return zlib.crc32((res.get("file_url") or res["id"]).encode())

def file_uri(res, force=False):
    """Uploads the PDF to the AI once and remembers the handle (re-uploads when it expired)."""
    s = sig(res)
    if not force:
        uri = store.file_get(res["id"], s)
        if uri:
            return uri
    uri = get_llm().upload_pdf(ep.download_pdf(res), f"{res['id']}.pdf")
    store.file_put(res["id"], uri, s)
    return uri

def with_files(res_list, run):
    """run(uris) -> result; retries once with fresh uploads if the AI says a file expired."""
    try:
        return run([file_uri(r) for r in res_list])
    except FileExpired:
        for r in res_list:
            store.file_forget(r["id"])
        return run([file_uri(r, force=True) for r in res_list])


# ---------------------------------------------------------------- prompts
def syllabus_text(subject):
    units = subject.get("units") or {}
    lines = [f"UNIT {k}: {v}" for k, v in units.items()]
    return "\n".join(lines) if lines else "(The syllabus for this subject has not been added yet.)"

def topics_of(subject):
    out = []
    for k, v in (subject.get("units") or {}).items():
        for t in re.split(r"[,;:–-]\s*", v):
            t = t.strip()
            if 3 < len(t) < 60:
                out.append((k, t))
    return out

def system_prompt(subject):
    return (
        f"You are ExamPrep AI, a friendly exam-preparation tutor for {subject.get('branch')} students, "
        f"semester {subject.get('semester')}, subject: {subject.get('name')} ({subject.get('credits')} credits).\n"
        "You may use ONLY these sources: the attached question paper PDF(s) and the syllabus below. "
        "Explain concepts that belong to the syllabus units in simple language, with short steps for numericals. "
        "Never invent questions that are not in the attached papers when you are asked what the paper contains. "
        "Keep answers focused and not longer than needed.\n\nSYLLABUS\n" + syllabus_text(subject)
    )

def out_of_scope_message(subject):
    sample = []
    seen = set()
    for u, t in topics_of(subject):
        if u not in seen:
            seen.add(u); sample.append(t)
        if len(sample) == 3:
            break
    hint = f" For example, ask about: {', '.join(sample)}." if sample else ""
    return (f"This is not in your syllabus for **{subject.get('name')}**. "
            f"I can only help with this paper and the syllabus units of this subject.{hint}")

def _msg(role, *parts):
    return {"role": role, "parts": list(parts)}

def _files(uris):
    return [{"file": u} for u in uris]


# ---------------------------------------------------------------- chat
def chat(ctx, message, history, scope):
    docs = _scope_docs(ctx, scope)
    def run(uris):
        msgs = [_msg("user", *_files(uris), {"text": "These are the attached question paper(s). Answer using them and the syllabus only."}),
                _msg("model", {"text": "Understood. I will use only the attached paper(s) and the syllabus."})]
        for h in (history or [])[-10:]:
            role = "model" if h.get("role") in ("assistant", "model") else "user"
            txt = str(h.get("text", ""))[:1500]
            if txt:
                msgs.append(_msg(role, {"text": txt}))
        guard = ("\n\n(If this question is NOT about this subject, its syllabus or the attached paper(s) - for example another "
                 "subject, general knowledge, coding help or chit-chat - set in_scope=false. A simple greeting is fine: answer it briefly.)")
        msgs.append(_msg("user", {"text": message[:2000] + guard}))
        return get_llm().generate(system_prompt(ctx.subject), msgs, schema=S.ChatOut, temperature=0.3)
    out = with_files(docs, run)
    if not out.in_scope or not out.answer.strip():
        return {"in_scope": False, "answer": out_of_scope_message(ctx.subject)}
    return {"in_scope": True, "answer": out.answer}

def _scope_docs(ctx, scope):
    if scope == "all" and ctx.papers:
        return ctx.papers[:8]
    return [ctx.doc]


# ---------------------------------------------------------------- extraction + stats
def extract(ctx_subject, res):
    key = f"ex:{res['id']}:{sig(res)}"
    hit = store.cache_get(key)
    if hit is not None:
        return hit
    units = ", ".join((ctx_subject.get("units") or {}).keys()) or "I, II, III, IV"
    merged = ep.is_merged(res)
    label_rule = ("This PDF contains several exams one after another. Label each question with its own exam "
                  "(term and month/year printed on that exam's first page, e.g. 'End Term Jan 2024')." if merged else
                  f"This PDF is one exam. Use exactly this label for every question: '{ep.label(res)}'.")
    prompt = (f"List EVERY question in the attached paper(s) (each sub-part separately if it has its own marks). {label_rule}\n"
              f"For each: question number, a short version of the question (max 140 chars), marks, the syllabus unit ({units}, or ? if unsure) "
              "and the closest topic taken from the syllabus text (copy the syllabus wording where possible so the same topic is named the same way every time).")
    def run(uris):
        return get_llm().generate(system_prompt(ctx_subject), [_msg("user", *_files(uris), {"text": prompt})],
                                  schema=S.Extraction, temperature=0.1, max_tokens=16000)
    out = with_files([res], run)
    qs = []
    valid_units = set((ctx_subject.get("units") or {}).keys())
    for q in out.questions:
        d = q.model_dump()
        d["unit"] = d["unit"].strip().upper().replace("UNIT", "").strip() or "?"
        if valid_units and d["unit"] not in valid_units:
            d["unit"] = "?"
        d["marks"] = max(0.0, float(d["marks"] or 0))
        d["topic"] = (d["topic"] or "Other").strip()[:60]
        qs.append(d)
    store.cache_put(key, qs)
    return qs

def exam_sort_key(label):
    y = re.search(r"(20\d\d)", label or "")
    m = next((MONTHS[w[:3]] for w in re.findall(r"[a-z]+", (label or "").lower()) if w[:3] in MONTHS), 0)
    return (int(y.group(1)) if y else 0, m, label)

def questions_for(ctx, scope):
    docs = ctx.papers if (scope == "all" and ctx.papers) else [ctx.doc]
    qs = []
    for d in docs:
        qs += extract(ctx.subject, d)
    return qs

def heat(questions, subject):
    """Marks distribution by unit and by topic (and by exam when several exams are included)."""
    total = sum(q["marks"] for q in questions) or 0
    exams = sorted({q["exam"] for q in questions}, key=exam_sort_key)
    units = {}
    topics = {}
    for q in questions:
        units[q["unit"]] = units.get(q["unit"], 0) + q["marks"]
        t = topics.setdefault(q["topic"].lower(), {"topic": q["topic"], "unit": q["unit"], "marks": 0, "count": 0, "by_exam": {}})
        t["marks"] += q["marks"]; t["count"] += 1
        t["by_exam"][q["exam"]] = t["by_exam"].get(q["exam"], 0) + q["marks"]
    pct = lambda v: round(100 * v / total, 1) if total else 0
    ulist = [{"unit": u, "marks": round(m, 1), "pct": pct(m)} for u, m in sorted(units.items(), key=lambda kv: (UNIT_ORDER.index(kv[0]) if kv[0] in UNIT_ORDER else 9, kv[0]))]
    tlist = sorted(({**t, "marks": round(t["marks"], 1), "pct": pct(t["marks"])} for t in topics.values()), key=lambda t: -t["marks"])
    return {"total_marks": round(total, 1), "exams": exams, "units": ulist, "topics": tlist}

def predict_stats(questions):
    """Chance that a topic appears, from how many past exams it appeared in (newer exams count more)."""
    exams = sorted({q["exam"] for q in questions}, key=exam_sort_key)
    if not exams:
        return []
    n = len(exams)
    weight = {e: 0.85 ** (n - 1 - i) for i, e in enumerate(exams)}      # newest = 1.0
    topics = {}
    for q in questions:
        t = topics.setdefault(q["topic"].lower(), {"topic": q["topic"], "unit": q["unit"], "exams": set(), "marks": 0})
        t["exams"].add(q["exam"]); t["marks"] += q["marks"]
    total_w = sum(weight.values())
    out = []
    for t in topics.values():
        w = sum(weight[e] for e in t["exams"])
        out.append({"topic": t["topic"], "unit": t["unit"], "appeared_in": len(t["exams"]), "of_exams": n,
                    "avg_marks": round(t["marks"] / len(t["exams"]), 1), "chance": round(100 * w / total_w)})
    return sorted(out, key=lambda t: (-t["chance"], -t["avg_marks"]))


# ---------------------------------------------------------------- features
def summary(ctx):
    key = f"sum:{ctx.doc['id']}:{sig(ctx.doc)}"
    hit = store.cache_get(key)
    if hit:
        return hit
    prompt = ("Write a revision summary of the attached paper for a student: 1) what the paper looks like (sections, marks pattern), "
              "2) the main topics asked, unit by unit, 3) five tips to score well. Use short headings and bullet points.")
    text = with_files([ctx.doc], lambda u: get_llm().generate(system_prompt(ctx.subject),
                       [_msg("user", *_files(u), {"text": prompt})], temperature=0.3))
    store.cache_put(key, text)
    return text

def quiz(ctx, n, unit):
    n = max(3, min(int(n or 8), 15))
    focus = f" Focus only on Unit {unit} of the syllabus." if unit else ""
    prompt = (f"Create {n} multiple-choice questions in the style of this university's exam, based on the attached paper and the syllabus.{focus} "
              "Each question has exactly 4 options and exactly one correct option. answer_index is 0-3. "
              "Add a one or two sentence explanation. Mix easy and medium difficulty. Do not repeat a question.")
    out = with_files([ctx.doc], lambda u: get_llm().generate(system_prompt(ctx.subject),
                     [_msg("user", *_files(u), {"text": prompt})], schema=S.QuizOut, temperature=0.7))
    good = [q.model_dump() for q in out.questions if len(q.options) == 4 and 0 <= q.answer_index <= 3 and q.question.strip()]
    if not good:
        raise LLMError("The AI could not make a quiz. Please try again.")
    return good

def flashcards(ctx, n):
    n = max(5, min(int(n or 12), 25))
    key = f"fc:{ctx.doc['id']}:{sig(ctx.doc)}:{n}"
    hit = store.cache_get(key)
    if hit:
        return hit
    prompt = (f"Make {n} flashcards for revising this paper: front = a term, question or formula prompt, back = a short, exact answer "
              "(max 40 words). Cover the topics that carry the most marks first.")
    out = with_files([ctx.doc], lambda u: get_llm().generate(system_prompt(ctx.subject),
                     [_msg("user", *_files(u), {"text": prompt})], schema=S.CardsOut, temperature=0.4))
    cards = [c.model_dump() for c in out.cards if c.front.strip() and c.back.strip()]
    store.cache_put(key, cards)
    return cards

def heatmap(ctx, scope):
    qs = questions_for(ctx, scope)
    h = heat(qs, ctx.subject)
    h["scope"] = "all" if (scope == "all" and ctx.papers) else "this"
    h["papers_used"] = len(ctx.papers) if h["scope"] == "all" else 1
    return h

def predict(ctx):
    docs = ctx.papers or [ctx.doc]
    ids = ",".join(sorted(d["id"] for d in docs))
    key = "pred:" + hashlib.md5((ctx.subject["id"] + ids + "".join(str(sig(d)) for d in docs)).encode()).hexdigest()
    hit = store.cache_get(key)
    if hit:
        return hit
    qs = []
    for d in docs:
        qs += extract(ctx.subject, d)
    stats = predict_stats(qs)
    prompt = ("Using ONLY these statistics from past papers and the syllabus, predict the questions most likely in the next exam. "
              "Write 10 exam-style questions, favouring topics with a high chance and high marks, spread across all units. "
              "For each give the topic, unit, marks and a one-line reason (e.g. 'asked in 4 of 5 papers').\n\nSTATISTICS:\n"
              + json.dumps(stats[:25]))
    out = get_llm().generate(system_prompt(ctx.subject), [_msg("user", {"text": prompt})], schema=S.PredictOut, temperature=0.4)
    res = {"stats": stats[:15], "predictions": [p.model_dump() for p in out.predictions],
           "papers_used": len(docs), "exams": sorted({q["exam"] for q in qs}, key=exam_sort_key)}
    store.cache_put(key, res)
    return res

def mock_paper(ctx):
    prompt = ("Create a mock end-term question paper for this subject, in the same format as this university: 75 marks, 9 questions. "
              "Question 1 is compulsory (15 marks): short objective/single-line questions covering the whole syllabus. "
              "Then each of the 4 units has two questions of 15 marks; a student attempts one of the two (so 'OR' between them), each question may have up to 5 sub-parts. "
              "Base it on the style and difficulty of the attached paper and the syllabus. Use markdown, put the unit in each heading, and finish with a short marking hint.")
    return with_files([ctx.doc], lambda u: get_llm().generate(system_prompt(ctx.subject),
                      [_msg("user", *_files(u), {"text": prompt})], temperature=0.8, max_tokens=8192))

def check_answer(ctx, question, answer):
    prompt = (f"A student answered an exam question. Grade it out of 10 like a strict but fair examiner.\n\nQUESTION:\n{question[:1500]}\n\n"
              f"STUDENT ANSWER:\n{answer[:4000]}\n\nGive the score, what they did well, what is missing, and a short model answer.")
    out = with_files([ctx.doc], lambda u: get_llm().generate(system_prompt(ctx.subject),
                     [_msg("user", *_files(u), {"text": prompt})], schema=S.CheckOut, temperature=0.2))
    d = out.model_dump(); d["score"] = max(0, min(10, float(d["score"])))
    return d

def study_plan(ctx, days):
    days = max(1, min(int(days or 7), 30))
    docs = ctx.papers or [ctx.doc]
    stats = []
    if all(store.cache_get(f"ex:{d['id']}:{sig(d)}") is not None for d in docs):
        qs = []
        for d in docs:
            qs += extract(ctx.subject, d)
        stats = predict_stats(qs)[:15]
    prompt = (f"Make a {days}-day revision plan for this subject. Put the high-chance, high-marks topics first and leave the last day for "
              "revision and a mock test. Use the syllabus units. Format: one heading per day, 2-4 bullets each."
              + (f"\n\nTopic statistics from past papers:\n{json.dumps(stats)}" if stats else ""))
    return get_llm().generate(system_prompt(ctx.subject), [_msg("user", {"text": prompt})], temperature=0.4)
