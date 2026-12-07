"""The AI model layer (Google Gemini). Everything model-specific lives here."""
import io, logging, re, time
from . import config

log = logging.getLogger("examprep-ai")

class LLMError(Exception):
    def __init__(self, user_message):
        super().__init__(user_message)
        self.user_message = user_message

class BusyError(LLMError):
    pass

class FileExpired(Exception):
    pass


class GeminiLLM:
    def __init__(self, api_key, models):
        from google import genai
        self._genai = genai
        from google.genai import types
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=70_000))   # 70 s, never hang forever
        self.models = models
        self._found = None

    def available_models(self):
        """Models this API key can really use (asked from Google). Cached."""
        if self._found is None:
            found = []
            try:
                for m in self.client.models.list():
                    name = (m.name or "").replace("models/", "")
                    acts = [str(a) for a in (getattr(m, "supported_actions", None) or [])]
                    if "flash" in name and "generateContent" in acts and not any(x in name for x in ("image", "tts", "live", "audio", "embed", "robotics", "computer")):
                        found.append(name)
            except Exception as e:
                log.warning("could not list models: %r", e)
            # stable names first, then newest-looking, "lite" last
            found.sort(key=lambda n: ("preview" in n or "exp" in n, "lite" in n, n), reverse=False)
            self._found = found
        return self._found

    def diagnose(self):
        out = {"configured_models": self.models, "available_flash_models": self.available_models(), "test": None}
        try:
            out["test"] = {"ok": True, "model": None, "reply": self.generate("Reply with the single word OK.", [{"role": "user", "parts": [{"text": "ping"}]}], max_tokens=20)[:40]}
        except LLMError as e:
            out["test"] = {"ok": False, "error": e.user_message, "detail": getattr(e, "detail", "")}
        return out

    # ---- files ----
    def upload_pdf(self, data: bytes, name: str) -> str:
        from google.genai import types
        try:
            f = self.client.files.upload(file=io.BytesIO(data),
                                         config=types.UploadFileConfig(mime_type="application/pdf", display_name=name[:100]))
            for _ in range(40):                                   # wait until Gemini has processed the PDF
                if "PROCESSING" not in str(f.state):
                    break
                time.sleep(1.5)
                f = self.client.files.get(name=f.name)
            if "FAILED" in str(f.state):
                raise LLMError("The AI could not read this PDF.")
            return f.uri
        except LLMError:
            raise
        except Exception as e:
            raise self._wrap(e)

    # ---- generation ----
    def generate(self, system, messages, schema=None, temperature=0.3, max_tokens=8192):
        from google.genai import types
        contents = []
        for m in messages:
            parts = []
            for p in m["parts"]:
                if "file" in p:
                    parts.append(types.Part.from_uri(file_uri=p["file"], mime_type="application/pdf"))
                else:
                    parts.append(types.Part.from_text(text=p["text"]))
            contents.append(types.Content(role=m["role"], parts=parts))
        cfg = dict(system_instruction=system, temperature=temperature, max_output_tokens=max_tokens)
        if schema is not None:
            cfg.update(response_mime_type="application/json", response_schema=schema)
        last = None
        tried = set()
        queue = list(self.models)
        discovered = False
        while queue:
            model = queue.pop(0)
            if model in tried:
                continue
            tried.add(model)
            for attempt in (1, 2):
                try:
                    r = self.client.models.generate_content(model=model, contents=contents,
                                                            config=types.GenerateContentConfig(**cfg))
                    text = r.text or ""
                    if schema is None:
                        return text
                    return schema.model_validate_json(_strip_fence(text))
                except Exception as e:
                    last = e
                    code = getattr(e, "code", None)
                    msg = str(e).lower()
                    if "file" in msg and ("not found" in msg or "permission" in msg or "does not exist" in msg):
                        raise FileExpired() from e
                    if code in (429, 500, 503) and attempt == 1:
                        time.sleep(_retry_delay(msg))
                        continue
                    if code in (404, 400) and "model" in msg:       # this model name is not available: try the next
                        log.warning("model %s not usable: %s", model, e)
                        break
                    if schema is not None and isinstance(e, ValueError) and attempt == 1:
                        continue                                    # broken JSON: try once more
                    break
            if not queue and not discovered and last is not None and getattr(last, "code", None) in (400, 404):
                discovered = True                                   # none of our names worked: ask Google what exists
                queue = [m for m in self.available_models() if m not in tried][:3]
        raise self._wrap(last)

    def _wrap(self, e):
        code = getattr(e, "code", None)
        log.error("Gemini error: %r", e)
        err = self._wrap2(e, code)
        err.detail = repr(e)[:300]
        return err

    def _wrap2(self, e, code):
        if code in (429, 503):
            return BusyError("The AI is busy right now (free quota). Please try again in a minute.")
        if code in (401, 403) or "api key" in str(e).lower():
            return LLMError("The AI is not set up correctly (API key problem). Please tell the site owner.")
        return LLMError("The AI could not answer that. Please try again.")


def _strip_fence(t):
    t = t.strip()
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", t)

def _retry_delay(msg):
    m = re.search(r"retry in ([\d.]+)s", msg)
    return min(float(m.group(1)), 20) if m else 4


class FakeLLM:
    """Offline stand-in used by the tests and the demo. No network, no key."""
    def __init__(self):
        self.calls = []

    def upload_pdf(self, data, name):
        self.calls.append(("upload", name))
        return f"fake://{abs(hash(name)) % 10**8}"

    def generate(self, system, messages, schema=None, temperature=0.3, max_tokens=8192):
        from . import schemas as S
        last = messages[-1]["parts"][-1].get("text", "")
        self.calls.append(("generate", schema.__name__ if schema else "text", last[:60]))
        if schema is S.ChatOut:
            if "ZZZ" in last:
                return S.ChatOut(in_scope=False, answer="")
            return S.ChatOut(in_scope=True, answer=f"**Demo answer.** You asked: _{last[:80]}_\n\n- Point one from the paper\n- Point two from the syllabus")
        if schema is S.Extraction:
            exam = "End Term Jan 2024"
            for m in messages:
                for p in m["parts"]:
                    mm = re.search(r"label for every question: '([^']+)'", p.get("text", ""))
                    if mm: exam = mm.group(1)
            qs = [("Q1", "Define the key terms of Unit I", 15, "I", "Basics"),
                  ("Q2", "Explain Boundary Value Analysis", 15, "II", "Boundary Value Analysis"),
                  ("Q3", "Describe Cyclomatic Complexity", 15, "II", "Cyclomatic Complexity"),
                  ("Q4", "Object oriented testing issues", 15, "III", "Object Oriented Testing"),
                  ("Q5", "Compare testing tools", 15, "IV", "Software Testing Tools")]
            return S.Extraction(questions=[S.Question(qno=a, text=b, marks=c, unit=d, topic=e, exam=exam) for a, b, c, d, e in qs])
        if schema is S.QuizOut:
            return S.QuizOut(questions=[S.MCQ(question=f"Demo question {i + 1}?", options=["A", "B", "C", "D"],
                                              answer_index=i % 4, explanation="Because of the demo reason.", unit="II") for i in range(6)])
        if schema is S.CardsOut:
            return S.CardsOut(cards=[S.Card(front=f"Term {i + 1}", back=f"Meaning {i + 1}", unit="I") for i in range(8)])
        if schema is S.PredictOut:
            return S.PredictOut(predictions=[S.Prediction(question=f"Likely question {i + 1}", topic="Boundary Value Analysis",
                                                          unit="II", marks=15, why="Asked in most past papers.") for i in range(5)])
        if schema is S.CheckOut:
            return S.CheckOut(score=7, strengths=["Clear definition"], missing=["Example"], model_answer="Model answer text.")
        return "## Demo\n\nThis is generated text.\n\n- item one\n- item two"


_llm = None
def get_llm():
    global _llm
    if _llm is None:
        if config.LLM_MODE == "fake":
            _llm = FakeLLM()
        else:
            if not config.GEMINI_API_KEY:
                raise LLMError("The AI is not set up yet (missing GEMINI_API_KEY). Please tell the site owner.")
            _llm = GeminiLLM(config.GEMINI_API_KEY, config.MODELS)
    return _llm
