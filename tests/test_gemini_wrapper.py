"""Checks our Gemini wrapper with the real SDK types, but a stubbed network (no key needed)."""
import types as pytypes
import pytest
from google.genai import errors
from app import schemas as S
from app.llm import GeminiLLM, BusyError, LLMError, FileExpired

def make(models=("m-good",)):
    return GeminiLLM("fake-key", list(models))

class Resp:
    def __init__(self, text): self.text = text

def api_error(code, msg):
    return errors.APIError(code, {"error": {"code": code, "message": msg, "status": "X"}})

def test_builds_request_and_parses_json():
    g, seen = make(), {}
    def fake(model, contents, config):
        seen.update(model=model, n=len(contents), roles=[c.role for c in contents], cfg=config)
        return Resp('```json\n{"in_scope": true, "answer": "hi"}\n```')
    g.client.models.generate_content = fake
    out = g.generate("SYS", [{"role": "user", "parts": [{"file": "https://x/files/abc"}, {"text": "q"}]},
                             {"role": "model", "parts": [{"text": "ok"}]}, {"role": "user", "parts": [{"text": "q2"}]}], schema=S.ChatOut)
    assert out.in_scope and out.answer == "hi"
    assert seen["roles"] == ["user", "model", "user"] and seen["cfg"].system_instruction == "SYS"
    assert seen["cfg"].response_mime_type == "application/json"

def test_falls_back_to_next_model_when_name_unavailable():
    g = make(("old-model", "new-model")); tried = []
    def fake(model, contents, config):
        tried.append(model)
        if model == "old-model": raise api_error(404, "models/old-model is not found for API version")
        return Resp("plain text")
    g.client.models.generate_content = fake
    assert g.generate("S", [{"role": "user", "parts": [{"text": "x"}]}]) == "plain text"
    assert tried == ["old-model", "new-model"]

def test_quota_error_becomes_friendly_busy_error(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    g = make()
    g.client.models.generate_content = lambda **k: (_ for _ in ()).throw(api_error(429, "quota exceeded, retry in 2s"))
    with pytest.raises(BusyError) as e:
        g.generate("S", [{"role": "user", "parts": [{"text": "x"}]}])
    assert "busy" in e.value.user_message.lower()

def test_expired_file_is_reported_for_reupload():
    g = make()
    g.client.models.generate_content = lambda **k: (_ for _ in ()).throw(api_error(403, "File abc123 does not exist or you do not have permission"))
    with pytest.raises(FileExpired):
        g.generate("S", [{"role": "user", "parts": [{"file": "u"}, {"text": "x"}]}])

def test_bad_key_message():
    g = make()
    g.client.models.generate_content = lambda **k: (_ for _ in ()).throw(api_error(400, "API key not valid"))
    with pytest.raises(LLMError) as e:
        g.generate("S", [{"role": "user", "parts": [{"text": "x"}]}])
    assert "api key" in e.value.user_message.lower()

def test_upload_waits_until_processed(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    g = make(); states = iter(["FileState.PROCESSING", "FileState.ACTIVE"])
    f = pytypes.SimpleNamespace(name="files/1", uri="https://gen/files/1", state="FileState.PROCESSING")
    g.client.files.upload = lambda **k: f
    def get(name):
        f.state = next(states); return f
    g.client.files.get = get
    assert g.upload_pdf(b"%PDF-1.4 x", "a.pdf") == "https://gen/files/1"


def test_discovers_real_model_when_configured_names_do_not_exist():
    g = make(("bad-1", "bad-2")); tried = []
    class M:
        def __init__(self, name, acts): self.name, self.supported_actions = name, acts
    g.client.models.list = lambda: [M("models/gemini-x-flash", ["generateContent"]), M("models/embed-flash", ["embedContent"]), M("models/pro-big", ["generateContent"])]
    def fake(model, contents, config):
        tried.append(model)
        if model.startswith("bad"): raise api_error(404, f"models/{model} is not found")
        return Resp("works")
    g.client.models.generate_content = fake
    assert g.generate("S", [{"role": "user", "parts": [{"text": "x"}]}]) == "works"
    assert tried == ["bad-1", "bad-2", "gemini-x-flash"]
