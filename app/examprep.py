"""Talks to the ExamPrep website server (read-only, no login needed)."""
import re
from urllib.parse import urlparse
import httpx
from . import config

class SourceError(Exception):
    """The paper / subject could not be loaded from ExamPrep."""

_client = httpx.Client(timeout=httpx.Timeout(90.0, connect=30.0), follow_redirects=False)

def _get(path):
    try:
        r = _client.get(config.API_BASE + path)
    except httpx.HTTPError as e:
        raise SourceError("Could not reach the ExamPrep website. It may be waking up, please try again in a minute.") from e
    if r.status_code == 404:
        raise SourceError("That subject or paper was not found on ExamPrep.")
    if r.status_code >= 400:
        raise SourceError(f"ExamPrep returned an error ({r.status_code}).")
    return r

def get_subject(subject_id):
    return _get(f"/api/subjects/{subject_id}").json()

def list_subjects(branch, semester):
    from urllib.parse import urlencode
    data = _get("/api/subjects?" + urlencode({"branch": branch, "semester": semester})).json()
    data = data if isinstance(data, list) else data.get("items", [])
    return [{k: x.get(k) for k in ("id", "name", "branch", "semester", "credits")} for x in data]

def list_resources(subject_id, kind):
    data = _get(f"/api/subjects/{subject_id}/resources?kind={kind}").json()
    return data if isinstance(data, list) else data.get("items", [])

def is_merged(res):
    return (res.get("title") or "").lower().startswith("full previous")

def label(res):
    return res.get("title") or "Paper"

def find_resource(subject_id, resource_id):
    for kind in ("paper", "notes"):
        for r in list_resources(subject_id, kind):
            if r["id"] == resource_id:
                return r
    raise SourceError("That paper was not found for this subject.")

def download_pdf(res):
    """Always downloads from the configured ExamPrep server, whatever host the link says."""
    path = urlparse(res.get("file_url") or "").path
    if not path.startswith("/files/") or not re.fullmatch(r"/files/[\w.\-]+", path):
        path = f"/api/resources/{res['id']}/download"
    try:
        with _client.stream("GET", config.API_BASE + path) as r:
            if r.status_code >= 400:
                raise SourceError("The PDF could not be downloaded from ExamPrep.")
            data = bytearray()
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > config.MAX_PDF_MB * 1024 * 1024:
                    raise SourceError("That PDF is too large for the AI.")
    except httpx.HTTPError as e:
        raise SourceError("Could not download the PDF. Please try again in a minute.") from e
    if not bytes(data[:5]).startswith(b"%PDF"):
        raise SourceError("That file is not a readable PDF.")
    return bytes(data)
