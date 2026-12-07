# ExamPrep AI

A small Python service that powers "Ask with AI" on ExamPrep. It loads a paper (or all papers of a subject)
plus the subject syllabus into Google Gemini and offers: chat (syllabus-only), summary, quiz, flashcards,
topic heatmap, paper prediction, mock paper, answer checker and study plan.

The website changes in one file only (`client/src/utils/constants.js`), which builds the link
`<AI URL>/?paperId=..&subjectId=..`.

## 1. Get a free Gemini API key
1. Open https://aistudio.google.com/apikey and sign in with Google.
2. Click **Create API key** and copy it. Never paste it in chat or commit it to GitHub.

## 2. Run locally (optional)
    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt
    copy .env.example .env      (then edit .env and paste your key)
    uvicorn app.main:app --port 8001

Open http://localhost:8001/?paperId=1&subjectId=1 (use real ids from your site).

## 3. Deploy on Render (second service)
1. Create a new GitHub repo (e.g. `Examprep-AI`) and push this folder to it.
2. Render -> New + -> Web Service -> pick that repo.
3. Runtime Python 3. Build command: `pip install -r requirements.txt`.
   Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Instance type: Free.
4. Environment variables:
   - `GEMINI_API_KEY` = your key
   - `EXAMPREP_API_BASE` = https://examprep-29u3.onrender.com
   - `EXAMPREP_SITE_URL` = your website URL (optional)
   - `GEMINI_MODELS` = optional, comma-separated model names if the defaults stop working
5. Deploy, copy the service URL (e.g. https://examprep-ai.onrender.com) and check `/health`.

## 4. Connect the website
- Replace `client/src/utils/constants.js` with the provided one.
- In the website's Render service (or `client/.env`) set `VITE_BOT_URL` to the AI service URL, then redeploy the website.

## Notes
- Free Render services sleep when idle; first open can take 30-60 seconds.
- Free Gemini has daily limits; the app shows a friendly "busy" message and rate-limits per IP.
- The AI only downloads PDFs from `EXAMPREP_API_BASE`.
- Tests: `pip install pytest` then `pytest`.
