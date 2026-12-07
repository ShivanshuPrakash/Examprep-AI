import os, sys, tempfile, threading, time
os.environ["LLM_MODE"] = "fake"
os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["EXAMPREP_API_BASE"] = "http://127.0.0.1:4999"
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.dirname(__file__))
import pytest, uvicorn, httpx

@pytest.fixture(scope="session", autouse=True)
def mock_site():
    import mock_examprep
    server = uvicorn.Server(uvicorn.Config(mock_examprep.app, port=4999, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True); t.start()
    for _ in range(50):
        try:
            httpx.get("http://127.0.0.1:4999/api/subjects/s1"); break
        except Exception:
            time.sleep(0.1)
    yield mock_examprep
    server.should_exit = True

@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from app.main import app, _hits
    _hits.clear()
    return TestClient(app)

@pytest.fixture()
def llm():
    from app.llm import get_llm
    l = get_llm(); l.calls.clear(); return l
