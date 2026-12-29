# Document search demo

Upload documents, ask a question in plain words, and get the passages that answer it, with the source shown. If an API key is set, Claude also writes a short answer from those passages and cites them.

This is a personal demo project. It is not client or employer work, and the sample documents are invented.

## What it does

1. You upload `.txt`, `.md` or `.pdf` files. The app keeps their text, split into short passages, and discards the files.
2. You ask a question.
3. The app ranks every passage against the question and returns the best four, each with its document name, position and score.
4. If `ANTHROPIC_API_KEY` is set, the passages and the question go to Claude, which writes an answer of up to 120 words using only those passages, with citations like `[1]`. With no key, this step is skipped and you get the passages alone.

The search step works by itself. The AI step sits on top of it and can fail without breaking anything: if the service is down, the passages are still returned.

## Run it

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
DJANGO_DEBUG=1 .venv/bin/python manage.py migrate
DJANGO_DEBUG=1 .venv/bin/python manage.py runserver
```

Open http://localhost:8000, add the two files from `sample_docs/`, and ask "How many days of annual leave do I get?".

To turn on written answers, set a key before starting the server:

```bash
export ANTHROPIC_API_KEY=your-key
```

`ANSWER_MODEL` chooses the model (default `claude-opus-5-5`).

## How it works

| File | Job |
|---|---|
| `search/extract.py` | Turns an upload into text. PDFs are read with pypdf. |
| `search/chunking.py` | Splits text into passages of roughly 300 to 800 characters, at paragraph and heading breaks. |
| `search/ranking.py` | Ranks passages with BM25, written out in about 40 lines of plain Python. |
| `search/answer.py` | Builds the prompt and calls Claude. Rejects a reply that was cut off, declined or empty. |
| `search/views.py` | The API: `GET/POST /api/documents/`, `DELETE /api/documents/<id>/`, `POST /api/ask/`. |
| `search/static/search/app.js` | The screen, in React. It is loaded from a CDN with `htm`, so there is no build step. |

### Why keyword search and not embeddings

Most AI search demos turn text into vectors with an embedding model and store them in a vector database. This one uses BM25, the keyword formula behind classic search engines, because:

- it needs no second paid service, no model download and no extra database;
- every result can be explained: a passage ranked first because it contains these words;
- for a few hundred pages of policies or manuals, where people ask using the document's own words, it finds the right passage.

Its weakness is wording. "Time off" will not find a passage that only says "leave". Embeddings fix that, and `rank()` is the one function to replace to add them.

### Two things testing found

Both were ranking mistakes on the sample documents, found by a test that asks five questions and checks the top passage.

1. **Two sections in one passage.** "How many days of annual leave do I get?" returned a passage that held both the sick leave and the leave request sections, because together they repeat "leave" and "days" more often. Starting a new passage at each Markdown heading fixed the mix-up.
2. **"gets" did not match "get".** The right passage says "gets 24 days"; the sick leave passage says "get 10 days" and won on that one word. Treating a final "s" as optional fixed it.

### Keeping the answer honest

The system prompt tells the model to use only the numbered passages, to cite each statement, and to reply "The documents do not answer this." when they do not. If no passage shares a word with the question, the model is not called at all.

## What has and has not been run

| Part | Status |
|---|---|
| Tests (36) | Pass locally. They cover splitting, ranking, PDF reading, every API route, bad uploads, and the answer step against a stand-in client. |
| Upload, search and delete | Run by hand in a browser against the development server, with the two sample documents. |
| Written answers from Claude | **Not yet run against the real service.** The code path is covered by tests with a stand-in client, which checks the request that would be sent and how each kind of reply is handled, but no real request has been made. |
| Deployment | Not deployed. It runs on Django's development server with SQLite. |

## Limits

- No accounts: anyone who can reach the server can upload, search and delete.
- Scanned PDFs have no text, so they are refused. There is no OCR.
- Every question re-reads all passages from the database. That is fine for hundreds of pages and too slow for millions.
- Word files and spreadsheets are not supported.
