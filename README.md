# Textbook-Grounded AI Assistant with Video

A capstone project that answers student queries using NCERT textbook content as context, generates spoken explanations via TTS, and produces short educational videos — all grounded in curriculum material.

---

## Project Structure

```
Textbook-Grounded-AI-Assistant-with-Video/
│
├── backend/
│   ├── app/                        # FastAPI application
│   │   ├── api/
│   │   │   └── routes/             # API route handlers (one file per feature)
│   │   ├── database/               # Qdrant client setup and query helpers
│   │   ├── llm/                    # LLM integration (prompt templates, Claude/GPT calls)
│   │   ├── rag/                    # RAG logic — retrieval, context assembly, reranking
│   │   ├── tts/                    # Text-to-speech generation
│   │   ├── utils/                  # Shared helpers (logging, config, validators)
│   │   └── video/
│   │       └── templates/          # Slide/video templates
│   │
│   ├── data/
│   │   ├── textbooks/              # Raw NCERT PDF files (gitignored — add locally)
│   │   └── vector_index/           # Local vector index cache (gitignored)
│   │
│   ├── outputs/
│   │   ├── audio/                  # Generated TTS audio files (gitignored)
│   │   ├── slides/                 # Generated slide images (gitignored)
│   │   └── videos/                 # Generated final videos (gitignored)
│   │
│   ├── scripts/
│   │   └── extract.py              # PDF ingestion pipeline → Qdrant
│   │
│   ├── .env.example                # Copy this to .env and fill in your keys
│   └── requirements.txt            # Python dependencies
│
├── frontend/
│   ├── public/                     # Static assets
│   └── src/
│       ├── components/             # Reusable UI components
│       ├── pages/                  # Page-level components (routes)
│       └── services/               # API calls to the backend
│
├── scripts/                        # Top-level utility scripts (setup, migrations, etc.)
├── tests/                          # Backend unit and integration tests
└── .gitignore
```

---

## Team Roles & Where to Work

| Role | Owner | Folder(s) |
|---|---|---|
| RAG & Pipeline | [Ujjwal Thapa](https://github.com/Ujjwl07) | `backend/scripts/`, `backend/app/rag/`, `backend/app/database/` |
| LLM Integration | — | `backend/app/llm/` |
| TTS & Video | — | `backend/app/tts/`, `backend/app/video/` |
| API / Backend | — | `backend/app/api/routes/` |
| Frontend | — | `frontend/src/` |

---

## Getting Started

### 1. Clone the repo

```bash
git clone https://github.com/Ujjwl07/Textbook-Grounded-AI-Assistant-with-Video.git
cd Textbook-Grounded-AI-Assistant-with-Video
```

### 2. Set up Python environment

```bash
python -m venv venv
source venv/bin/activate      # Mac/Linux
venv\Scripts\activate         # Windows

pip install -r backend/requirements.txt
```

### 3. Configure environment variables

```bash
cp backend/.env.example backend/.env
```

Open `backend/.env` and fill in:

```
QDRANT_URL=https://your-cluster-id.region.cloud.qdrant.io
QDRANT_COLLECTION=textbook_chunks
EMBEDDING_MODEL=all-MiniLM-L6-v2
```

> Set the Qdrant key in MongoDB using the Swagger setup below. Use a write-capable credential for textbook indexing.

### 4. Add textbook PDFs

Place NCERT PDFs under `backend/data/textbooks/` following this folder structure:

```
backend/data/textbooks/
└── Class 10 Science Part 1/
    ├── 1-chemical-reactions.pdf
    ├── 2-acids-bases-salts.pdf
    └── ...
└── Class 10 Science Part 2/
    └── ...
```

The ingestion script auto-reads class, subject, part, and chapter number from the folder and file names — no manual mapping needed.

### 5. Run the ingestion pipeline (RAG setup)

```bash
# Ingest a single PDF
python backend/scripts/extract.py backend/data/textbooks/Class\ 10\ Science\ Part\ 1/1-chemical-reactions.pdf

# Ingest an entire directory
python backend/scripts/extract.py backend/data/textbooks/

# Force re-ingest (skip duplicate check)
python backend/scripts/extract.py backend/data/textbooks/ --force
```

---

## Module Details

### `backend/scripts/extract.py` — PDF Ingestion Pipeline
Parses NCERT PDFs → chunks text by markdown headers → embeds with `all-MiniLM-L6-v2` → stores in Qdrant Cloud.

- Uses `pymupdf4llm` for text extraction, falls back to PaddleOCR for scanned pages
- Skips answer keys and appendix files automatically
- Chunks tables row-by-row so each row is independently searchable
- Adds last 500 chars of previous chunk as context window

### `backend/app/database/` — Qdrant Client
Put Qdrant query helpers here. The collection is `textbook_chunks`. Each point has these payload fields:

| Field | Description |
|---|---|
| `pdf_name` | Stem of the source PDF |
| `class_level` | e.g. `"10"` |
| `subject` | e.g. `"Science"` |
| `part` | e.g. `"Part 1"` |
| `chapter_number` | Integer |
| `chapter_name` | e.g. `"Chemical Reactions"` |
| `section` | Markdown `##` header the chunk falls under |
| `chunk_type` | `"text"` or `"table_row"` |
| `content` | The actual chunk text |
| `previous_text` | Last 500 chars of the previous chunk (context) |

### `backend/app/rag/` — Retrieval Logic
Put the retrieval and context-assembly code here. Query flow:
1. Embed user query with the same `all-MiniLM-L6-v2` model
2. Search Qdrant with cosine similarity
3. Optionally filter by `class_level` / `subject`
4. Assemble top-k chunks into a prompt context

### `backend/app/llm/` — LLM Integration
Put prompt templates and LLM API calls here. The LLM receives the retrieved chunks as context and generates the answer.

### `backend/app/tts/` — Text-to-Speech
Takes the LLM answer and converts it to audio. Output files go to `backend/outputs/audio/`.

### `backend/app/video/` — Video Generation
Combines slides + audio into a short educational video. Output goes to `backend/outputs/videos/`.

### `backend/app/api/routes/` — API Endpoints
FastAPI routes. Each feature gets its own file, e.g. `query.py`, `video.py`, `health.py`.

### `frontend/src/` — React Frontend
- `components/` — shared UI pieces (chat bubble, video player, loader)
- `pages/` — full page views
- `services/` — `axios` / `fetch` wrappers for backend API calls

---

## Notes

- Never commit `backend/.env` — it's gitignored. Share credentials privately.
- `backend/data/textbooks/`, `backend/outputs/`, and `backend/data/vector_index/` are gitignored — generated or large files stay local.
- Each member installs their own dependencies; add new packages to `backend/requirements.txt` and commit it.

## Rotate provider API keys after deployment

The FastAPI Swagger UI at `/docs` includes an **admin / API keys** section.
MongoDB stores the encrypted provider credentials in `runtime_provider_keys`.
Provider keys are read only from MongoDB.

1. Generate a Fernet key with
   `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`.
   Set it as `RUNTIME_KEYS_ENCRYPTION_KEY` in the backend deployment secrets
   (or `backend/.env` locally). Use the same value on every backend instance and
   keep a backup in the deployment secret manager so the stored keys can be read
   after a restart.
2. Set `ADMIN_BOOTSTRAP_EMAIL` to the email of a trusted, verified Clerk account
   and start the backend. Existing administrators with verified Clerk emails can
   also use this API. Review the MongoDB `admins` collection before enabling
   rotation on an existing installation. This is a Clerk sign-in email,
   independent of the MongoDB account. The legacy placeholder
   `admin@admin.com` no longer grants access by default. To revoke a
   bootstrap administrator, remove the setting and their entry in `admins`.
3. Sign in as the administrator. In the browser DevTools Network tab for the
   signed-in app, inspect a request such as `GET /api/auth/me` and copy the
   token from its `Authorization: Bearer …` header. In Swagger, click
   **Authorize** and paste just the token. If it expires, copy one from a
   fresh request.
4. Run `GET /api/admin/api-keys` to see the provider names, required fields,
   and where each provider gets its configuration. Use
   `PUT /api/admin/api-keys/{provider}` to replace a provider's credentials.
   For example, select `gemini` and submit this body with your new key.

   ```json
   {
     "values": {
       "GEMINI_API_KEY": "<new key>"
     }
   }
   ```

   Use `DELETE /api/admin/api-keys/{provider}` to remove that provider's
   credentials. Features that require the key will report an error. Responses include configuration metadata only.
   Use HTTPS for deployed Swagger access and keep request-body capture disabled
   for these routes in proxies and monitoring.

Supported providers are Gemini, Groq, OpenRouter, Sarvam, Qdrant, VMake, and
Cloudinary. Submit the three Cloudinary fields together. The separate
`gemini-pyq` entry takes a comma-separated list. The PYQ ingestion CLI loads
its dedicated MongoDB key pool at startup, even in JSON-only extraction mode.
Textbook indexing uses the stored Qdrant credential and requires write access.
Set `VIDEO_STORAGE=local` explicitly for local video files. Cloudinary mode
requires all three stored Cloudinary fields.

Updates take effect in the worker that handles the write immediately and
normally reach other workers within five seconds. Work already in progress can
finish using its previous credentials. The endpoint saves credentials without
checking them with the provider. Verify a new key by exercising the relevant
feature before revoking the old key.

Keep MongoDB connection settings, the Fernet key, and the media JWT signing key
in backend deployment configuration. The Clerk backend secret is stored in
MongoDB as the `clerk` group. For initial setup or recovery from an invalid
Clerk key, seed that encrypted record using trusted MongoDB access before
signing in. In Swagger, replace it with a key from the same Clerk instance.
The public Clerk publishable key and frontend API URLs are Vite build-time settings.

### Animated lesson rendering

The default segment encoder streams frames to FFmpeg and starts one encoding worker per lesson.
Keep `VIDEO_PARALLEL=1` and VMake backgrounds disabled to use this path. Set
`VIDEO_RENDER_WORKERS` to increase encoder concurrency after measuring peak memory.
Intermediate animation frames use the video's temporary directory and are removed after assembly.
Allow writable temporary storage on the backend worker.

For Manim scenes on Debian/Ubuntu with Python 3.12, install the native build and media tools
and create an isolated renderer environment during the image build:

```sh
apt-get update && apt-get install -y --no-install-recommends build-essential pkg-config libcairo2-dev libpango1.0-dev ffmpeg fonts-dejavu-core
python -m venv /opt/lesson-manim
/opt/lesson-manim/bin/pip install 'manim==0.19.0'
```

Set `MANIM_PYTHON=/opt/lesson-manim/bin/python` in the backend environment.
Set `MPLCONFIGDIR` to a writable directory on read-only hosts. The backend keeps its own
Python dependencies. Without Manim, the native force diagram and progressive slides still render.
The render statistics include a `scene_renderers` entry per scene.
