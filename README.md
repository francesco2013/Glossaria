# Glossaria

**A sleek, local-first universal document parser and translator.** Drop in a manual, contract, spreadsheet, presentation, ebook, subtitle track, localization file, or scanned page — Glossaria keeps the structure intact, translates every block, and hands the result back in a clean file.

It runs entirely on your machine: parsed documents stay in memory until translated, history lives in local SQLite, and API keys live in a local `0600` config file (or environment variables). ONNX Runtime's native telemetry is disabled before import, there are no accounts, and nothing is stored in the cloud.

![Glossaria split-pane workspace in dark mode](docs/screenshots/workspace-dark.png)

## Highlights

- **Universal parsing with structure kept** — headings, paragraphs, bullet/numbered lists, tables, code blocks, quotes, key paths, and subtitle timestamps become a structured intermediate representation.
- **Drag-and-drop, file picker, camera capture, and direct paste** — accepts all formats below, auto-detects Markdown structure in pasted text, and previews format, pages, words, characters, detected language with confidence, and parser warnings.
- **Mobile camera capture** — **Take photo** on the home screen or the camera icon in the workspace opens an in-app camera preview where the browser allows it, with rear/front switching, shutter, preview, and retake. On plain HTTP or when live capture is unavailable, it falls back to the device’s native camera input. Captured photos go through local OCR and automatic language detection before translation.
- **First-class providers, configured in the UI** — DeepSeek, OpenRouter, xAI, and a Custom / Local (Ollama, LM Studio, vLLM, gateway) OpenAI-compatible endpoint. Add, replace, clear, and test API keys from the sidebar; saved keys are only ever shown as a mask.
- **Context-aware translation** — smart chunking by structural block with neighboring text as context, custom glossary enforcement (term pairs or do-not-translate), source language auto-detection with confidence or manual override, 80+ target languages, and five registers: Natural, Formal, Technical, Literary, Concise.
- **Live progress with control** — stream progress per chunk and block, cancel at any time, retry a single failed block or all unfinished blocks, and edit any completed translation inline (edits auto-save).
- **Synchronized split-pane workspace** — original on the left, translation on the right; hover a block to highlight its counterpart; one-click copy per block or for the whole document.
- **Ten clean export formats** — `.docx`, `.pdf`, `.md`, `.txt`, `.html`, `.srt`, `.vtt`, `.xlsx`, `.csv`, and `.json`, defaulting to the closest matching format for the input.
- **Local history** — every translation is saved in SQLite with search across titles, source text, and translated text; reopen, edit, or delete with confirmation.
- **Editorial dark/light themes** — deep charcoal canvas with a warm gold accent by default, locally bundled typography (Newsreader, Inter, JetBrains Mono), subtle borders, responsive layout, non-blocking toasts.

<details>
<summary>More screenshots (home, light theme, provider settings)</summary>

![Home screen](docs/screenshots/home-dark.png)

![Workspace in light mode](docs/screenshots/workspace-light.png)

![Provider settings](docs/screenshots/providers-dark.png)

*Screenshots use the built-in Custom / Local provider against a local OpenAI-compatible test endpoint; no hosted model was called.*

</details>

## Quick start

Prerequisites: **Python 3.11+** (tested on 3.13), **Node.js 18+ / npm** for the first frontend build, and the **Pango/HarfBuzz** runtime libraries for PDF export. OCR works out of the box through the bundled RapidOCR models. Optional Tesseract support is described below.

```bash
# from the project root
./start.sh
# open http://127.0.0.1:8000
```

`start.sh` is the single startup path. On first run it creates `.venv`, installs `backend/requirements.txt`, installs frontend packages (`npm ci`), builds the React app, then serves the API and built UI from one Uvicorn process. Later runs skip work that is already up to date. Set `GLOSSARIA_HOST` / `GLOSSARIA_PORT` to change the bind address, and optionally copy `.env.example` to `.env` for environment configuration (`.env` is gitignored). The first browser visit opens the five-step setup guide automatically; see [First-run setup guide](#first-run-setup-guide).

**PDF export system dependency (WeasyPrint):**

- Debian / Ubuntu: `sudo apt-get install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b` (plus `python3-venv`, `nodejs`, `npm`)
- macOS: `brew install pango`
- Windows: install the Pango/GTK runtime, e.g. via MSYS2, and make sure its `bin` folder is on `PATH`.

Everything except PDF export works without Pango; if WeasyPrint cannot load, choose another export format and the UI will show a clear error.

### OCR notes

- **Bundled:** RapidOCR + ONNX Runtime (installed from `requirements.txt`) reads scanned PDF pages, images, and camera photos locally. It is best for Latin and Chinese/Japanese/Korean text among others; accuracy varies with scan quality.
- **Optional wider language coverage:** install the Tesseract binary and `pytesseract` into `.venv`. When both are present, Glossaria prefers Tesseract. Set the language packs with `GLOSSARIA_OCR_LANGS` (default `eng`, e.g. `eng+deu+fra`). On Debian/Ubuntu: `sudo apt-get install tesseract-ocr tesseract-ocr-deu`, then `.venv/bin/pip install pytesseract`.
- Scanned pages that cannot be read are never silently skipped: the page's warnings appear in the document header, and an image-only file with no OCR engine returns a clear error.

## First-run setup guide

The first time Glossaria starts on a machine, it shows a guided setup over the workspace instead of dropping you straight onto an empty home screen. The guide has five short steps:

1. **Welcome** — what Glossaria does and how the next steps work.
2. **Engine** — choose DeepSeek, OpenRouter, xAI, or Custom / Local (Ollama, LM Studio, vLLM, gateway).
3. **Connect** — enter the API key and optionally adjust the model or custom base URL, test the connection, and save. The key goes straight to the local `0600` config file and is cleared from the page’s draft state.
4. **Your data** — shows the exact local paths for the data folder, provider config/keys file, and SQLite history, with a note on what is *not* written to disk.
5. **Ready** — confirms the active engine and offers a first action: try the bundled sample, open a file, or paste text.

![First-run setup wizard welcome step](docs/screenshots/setup-welcome.png)

![First-run setup wizard data-location step](docs/screenshots/setup-privacy.png)

You can skip the guide with **Skip setup** (or close it when reopening it later). Finishing or skipping writes `onboarding_completed` into the local `config.json`, so the guide does not return on the next launch. To reopen it at any time, go to **Providers → Open the step-by-step setup guide**. Deleting the data folder (or removing that flag) resets first-run state and the guide will appear again.

## Setting up providers and keys

Open **Providers** in the sidebar (or click the provider badge in the header). The first-run guide walks through the same fields; this panel is the permanent home for switching providers, replacing or clearing keys, refreshing model lists, and running connection checks.

| Provider | Base URL | Suggested models | Key needed |
| --- | --- | --- | --- |
| **DeepSeek** | `https://api.deepseek.com/v1` | `deepseek-chat`, `deepseek-reasoner` | Yes |
| **OpenRouter** | `https://openrouter.ai/api/v1` | `openrouter/auto`, plus any model ID (live picker refresh) | Yes |
| **xAI** | `https://api.x.ai/v1` | `grok-3-mini`, `grok-3`, `grok-4`, … | Yes |
| **Custom / Local** | `http://localhost:11434/v1` by default, editable | any OpenAI-compatible model ID | Optional |

- Type a model ID or choose from suggestions; **Refresh models** calls the provider's `/models` endpoint. OpenRouter and custom endpoints accept any model ID you enter.
- **Save key** writes the key to `backend/data/config.json` (or `$GLOSSARIA_DATA_DIR/config.json`) with `0600` permissions inside a `0700` directory. The key is never returned by the API after saving — only a mask such as `••••••••7890` and the source (`config` or `environment`).
- **Replace / Clear** update or remove a saved key; if an environment key exists, clearing the saved key falls back to it. Keys from the environment are never written to disk by Glossaria.
- **Test connection** first verifies `/models`, then sends a tiny chat prompt with the current model to validate credentials and model access. It uses draft values if you have typed a new key/model, and does not save them. The prompt consumes a few tokens.
- Environment variables are checked when no saved key exists: `DEEPSEEK_API_KEY`, `OPENROUTER_API_KEY`, `XAI_API_KEY`, and for local endpoints `GLOSSARIA_CUSTOM_API_KEY` (also `OPENAI_API_KEY`, `OLLAMA_API_KEY`, `CUSTOM_API_KEY`). `.env.example` lists all supported variables.
- Active-provider selection is stored alongside the config; the header badge always shows the current provider and model and turns amber when a required key is missing.

Keys are never written to history, exports, logs, or the browser after the Save action; request validation errors do not echo raw input values.

## Using Glossaria

1. **Drop a file, pick one, paste text, or take a photo.** Multiple files are not queued — the first dropped file is parsed. Camera captures and file uploads use the same local OCR path. Parser warnings (OCR uncertainty, skipped obsolete entries, hidden media, etc.) appear as "parsing notes" in the workspace.
2. **Set the brief.** Source defaults to Auto, which uses the detected language shown with its confidence; choose a specific language to override it. Then pick the target language, register, and optional glossary terms. The provider comes from the active header badge.
3. **Translate.** Blocks are chunked by structure with neighboring context. The target pane fills in block by block; the progress strip reports blocks and chunks and offers **Cancel**. Code blocks are kept verbatim and marked accordingly.
4. **Refine.** Click any translated text, heading, list item, table cell, cue, or localization value to edit it. Edits auto-save to history. A failed block shows its error and a **Retry** button; **Retry unfinished** retries all non-done blocks.
5. **Export or copy.** Export uses the input's closest matching format by default — click the split button for that format, or open the chevron for all ten. **Copy** copies the full translated document (timestamps and key labels included); each block has its own copy button.
6. **Reopen past work.** Search history by title, original text, or translated text; click to reopen, use the trash icon to delete after confirmation.

The translation pane header follows the target language of the current translation; changing the language/style selectors afterwards prepares the next run ("Translate again"), while exporting/copying still uses the current translation's language.

## Camera capture and automatic language detection

![Camera capture on mobile](docs/screenshots/camera-mobile.png)

**Camera capture.** Use **Take photo** on the home screen or the camera icon in the workspace toolbar. The workflow is built for phones and tablets but works in a desktop browser with a webcam too:

- **In-app camera (secure contexts):** On HTTPS or localhost, Glossaria opens a live camera preview using the device’s environment-facing camera. You can switch to the front camera, take the photo, review it, retake it, and then click **Use this photo**. The stream is stopped when the preview closes, and the captured JPEG is capped at 2200px on its longest edge.
- **Native-camera fallback:** On plain HTTP (for example, a phone opening `http://192.168.x.x:8000`) or when the browser cannot use `getUserMedia`, the button opens a hidden `<input type="file" accept="image/*" capture="environment">`, which hands off to the phone’s native camera app. The same fallback is offered inside the camera modal as **Use system camera** if permission is denied or no camera is found.
- **Local OCR, then translate:** The photo is sent to the local `/api/parse` endpoint, OCR extracts paragraph blocks with an OCR-accuracy note, and the workspace opens ready to translate. Live camera frames never leave the device; only the photo the user explicitly confirms is sent (to the local backend), and only when they translate does extracted text go to the configured translation provider.
- **Permissions:** The browser asks for camera access when the in-app preview starts. If access is blocked, allow it in site settings and try again, or use **Use system camera**. In-app live capture requires HTTPS or localhost; the native fallback works without HTTPS.

**Automatic language detection.** The source language defaults to **Auto** for every input: files, pasted text, OCR’d PDF pages and images, and camera captures.

- On every parse the backend runs `langdetect` over the translatable text, maps the result to the closest catalog language, and returns both `detected_language` and `detected_language_confidence` from `/api/parse`. The values are stored with the document and its history record.
- The UI surfaces this immediately: the source selector reads **Auto · English**, the document header and original pane show **Auto-detected · English (100%)**, and the “Document ready” toast reports the detected language. The OpenAPI schema at `/docs` includes the confidence field.
- When the translation runs, the detected language is passed into the system prompt as “auto-detected Spanish (es); verify from the text”. Selecting a specific source language in the From menu overrides automatic detection for that run.
- Detection is best-effort: very short strings (under 12 characters), mixed-language documents, and OCR with heavy errors can be ambiguous. The confidence percentage and manual override make that visible and correctable.

## Supported formats

| Input | Extensions | What is preserved / notes | Default export |
| --- | --- | --- | --- |
| Plain text | `.txt`, `.text`, `.log` | Paragraphs; heuristic bullet/numbered lists; legacy encodings | `.txt` |
| Markdown | `.md`, `.markdown`, `.mdown` | Headings, lists, tables, quotes, fenced code and raw HTML blocks; YAML front matter kept verbatim; inline emphasis/links flatten to text | `.md` |
| HTML | `.html`, `.htm`, `.xhtml` | Headings, paragraphs, nested lists, tables/captions, `<pre>` code, quotes, alt text; scripts/styles dropped; embedded images flagged | `.html` |
| PDF | `.pdf` | Text blocks, font-size/bold heading heuristics, detectable tables, page numbers; scanned pages go through OCR; password-protected PDFs fail clearly | `.pdf` |
| Word | `.docx` | In-order headings, paragraphs, lists, tables, quotes, monospace/code paragraphs; page count from document properties; headers/footers/footnotes flagged if present | `.docx` |
| OpenDocument | `.odt` | `text:h`, paragraphs, lists (ordered/unordered detection from styles), tables, title/page count from metadata | `.docx` |
| PowerPoint | `.pptx` | Slide titles, bullets with levels, tables, speaker notes; pictures/charts flagged (not OCR'd) | `.docx` |
| Excel | `.xlsx`, `.xlsm` | One table per sheet, cached values, header detection; uncalculated formulas kept as formula text with a warning; 20,000 rows/sheet safety cap with warning | `.xlsx` |
| CSV / TSV | `.csv`, `.tsv` | Delimiter sniffing (`;`, tab, `|`, comma), quoting, padded rows, header heuristic; up to 100,000 rows | `.csv` |
| EPUB | `.epub` | Chapters in spine order with HTML structure; navigation document skipped; title from Dublin Core metadata | `.html` |
| RTF | `.rtf` | Text paragraphs and list-marker heuristics; advanced RTF tables/text boxes/tracked changes are not preserved and are flagged | `.docx` |
| Subtitles | `.srt`, `.vtt` | Cue text and timestamps normalized to `HH:MM:SS.mmm`; basic subtitle tags removed; WebVTT header metadata, `NOTE`/`STYLE`/`REGION` blocks skipped; voice tags become `Name:` labels | Same as input |
| JSON / YAML | `.json`, `.yaml`, `.yml` | Every non-empty string leaf becomes a key-value block; keys, numbers, booleans, empty strings and nesting are kept for reconstruction | `.json` |
| PO | `.po`, `.pot` | `msgid` and `msgid_plural` blocks, context labels, fuzzy entries included, obsolete entries skipped with a note; header preserved | `.json` |
| Images | `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff`, `.gif` | Local OCR paragraphs, camera capture support, and an OCR-accuracy note | `.txt` |

`ODT`, `PPTX`, `RTF`, `EPUB`, `YAML`, `PO`, and images do not have their own exporters above; their default maps to the closest clean format (`.docx`, `.html`, `.json`, or `.txt`). Any of the ten export formats can be chosen from the menu. Marked-up formats are flattened to plain inline text; block-level structure is what the pipeline preserves. Code blocks are never sent for translation.

### Export behavior worth knowing

- **Completeness guard:** exporting is refused with a clear message while any translatable block is unfinished or failed, rather than writing blank sections. Retry/finish first.
- **Word:** real heading styles, list markers with levels, real tables, quote/caption styles, monospace code, title metadata, right alignment for RTL targets. **PDF:** generated from a clean semantic HTML/CSS layout with WeasyPrint (page numbers, embedded structure, system font fallback for non-Latin scripts). **HTML:** self-contained document with semantic markup and no external assets.
- **Subtitles:** properly timed subtitle cues keep their exact timestamps. When a non-subtitle document (or extra prose in a mixed document) is exported as SRT/VTT, every block becomes a timed cue placed after the last original cue, with duration based on text length — no text is dropped.
- **Spreadsheets:** spreadsheet-only inputs map one table per sheet, keeping header styling/freeze panes. Mixed documents go to a single `Document` sheet (or rows for CSV) with text, embedded table grids, and code kept in order.
- **JSON:** JSON/YAML localization inputs reconstruct the original tree with translated leaves; PO exports as a clean gettext entry list; other documents export as a structured `{title, source_format, target_language, blocks}` document.
- **Markdown:** tables always receive a header separator row (the first row becomes the table header); code fences grow to avoid backtick collisions. `.txt` and `.html` include captions, key labels, quote blocks, and subtitle timestamps.

## Architecture

```
Glossaria/
├── start.sh                      # single production launcher (venv + build + Uvicorn)
├── backend/
│   ├── app/
│   │   ├── main.py               # FastAPI app, endpoints, static frontend mount
│   │   ├── telemetry.py          # early ONNX Runtime / OCR telemetry guards
│   │   ├── models.py             # Pydantic blocks, output blocks, settings, requests
│   │   ├── config.py / formats.py / languages.py
│   │   ├── parsers/              # registry + text, html_docs, pdf, office, tabular, ebook, subtitles, structured, images, ocr
│   │   ├── translators/          # providers.py, chunker.py, prompts.py, engine.py
│   │   ├── services/             # jobs.py (async jobs + SSE), history.py (SQLite)
│   │   └── exporters/            # registry + text_formats, html_formats, docx_format, office_formats, subtitles, json_format
│   ├── tests/                    # 109 pytest tests
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/
│   ├── src/                      # React + TypeScript + Tailwind; components, lib, types
│   ├── index.html / vite.config.ts / tailwind.config.js
│   └── package.json / package-lock.json
├── docs/screenshots/             # screenshots used in this README
├── .env.example
└── .gitignore
```

Flow: upload/paste → parser registry → `ParsedDocument` (blocks + metadata + warnings) → `JobManager` with the active provider → context-carrying structural chunks → `TranslationEngine` → `OutputBlock`s streamed over SSE and saved in SQLite → exporter registry → download. The frontend never receives saved API keys, only masked provider status.

### API overview

Useful if you want to script Glossaria. Interactive docs are at `/docs` while the server is running.

| Method & path | Purpose |
| --- | --- |
| `POST /api/parse` | Multipart upload (`file`) or form text (`text`, optional `format_hint=auto\|text\|markdown`) → parsed document JSON |
| `GET /api/providers`, `PUT /api/providers/{id}`, `POST /api/providers/{id}/activate` | List masked provider state, update model/base URL/key or clear it, switch active provider |
| `POST /api/providers/{id}/test`, `POST /api/providers/{id}/models` | Connection check with optional draft values; live model list with fallback suggestions |
| `POST /api/jobs` | Start a translation from `{document, settings}` → job summary |
| `GET /api/jobs/{id}/events?after=N` | Server-Sent Events: `job`, `chunk_start`, `block`, `block_error`, `chunk_done`, `done` (each with a monotonic `seq`) |
| `POST /api/jobs/{id}/cancel`, `POST /api/jobs/{id}/retry` | Cancel a running job; retry all unfinished blocks or `{block_indices:[…]}` |
| `GET /api/history?q=&limit=&offset=` | Search saved translations by title/source/translation |
| `GET/PATCH/DELETE /api/history/{id}` | Reopen, auto-save inline edits/title, delete |
| `POST /api/export` | `{format, document, output_blocks, title, target_language}` → file download |
| `GET /api/setup`, `POST /api/setup/complete` | First-run guide state and local storage paths; mark setup finished/skipped (persisted in config) |
| `GET /api/health`, `/api/languages`, `/api/formats` | Service status and catalogs |

## Development and tests

```bash
# backend API with reload (terminal 1)
python3 -m venv .venv
. .venv/bin/activate
pip install -r backend/requirements-dev.txt
uvicorn app.main:app --reload --app-dir backend --port 8000

# frontend dev server with HMR and /api proxy to :8000 (terminal 2)
cd frontend
npm install
npm run dev            # http://localhost:5173

# tests
cd backend && pytest -q
```

The test suite (109 tests) covers every parser including generated PDF/DOCX/ODT/PPTX/XLSX/EPUB fixtures and mocked OCR, the structure-preserving chunker (tables split only between rows, code excluded, context bounds, retries), provider config validation and `0600` persistence, key masking/redaction and mocked HTTP calls, all exporters, API/job integration with a mocked provider (SSE flow, partial errors, retry-block, cancel, export, history search/edit/delete), first-run setup state persistence, language auto-detection with confidence (including OCR images and prompt injection), and telemetry suppression. Useful environment knobs: `GLOSSARIA_DATA_DIR`, `GLOSSARIA_MAX_UPLOAD_MB` (default 40), `GLOSSARIA_MAX_TEXT_CHARS` (default 2,000,000), `GLOSSARIA_OCR_LANGS`, `GLOSSARIA_CORS_ORIGINS`.

## Telemetry and network access

Glossaria contacts only the translation provider you configure and the package registries used during setup; its own frontend, fonts, parsers, and history have no external telemetry or version checks.

- **ONNX Runtime 1DS telemetry is switched off at every layer.** `ORT_DISABLE_TELEMETRY=1` is exported by `start.sh` (after loading `.env`, so a local file cannot re-enable it), assigned in `backend/tests/conftest.py`, and initialised with `os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")` in `backend/app/telemetry.py`, `backend/app/__init__.py`, and `backend/app/parsers/ocr.py`. In addition, `onnxruntime.disable_telemetry_events()` is called as the first executable step of backend startup (package import / `main.py`), when the OCR parser is imported, and again immediately before RapidOCR constructs its ONNX Runtime engine. The native client that would otherwise upload to `mobile.events.data.microsoft.com` is therefore disabled before any model session exists.
- **Defence in depth:** `DO_NOT_TRACK=1` and `HF_HUB_DISABLE_TELEMETRY=1` are set alongside the ONNX Runtime flag for optional OCR/ML extras, and `start.sh` disables pip/npm update notifiers. FastAPI's optional OpenTelemetry auto-configuration is explicitly disabled in `create_app()` when the installed FastAPI supports it. Tests that import the backend with a clean environment verify that these guards are set by the application itself.
- **Dependency review:** RapidOCR ships **no telemetry or version-check code**. Its only network code is the model downloader (`rapidocr/utils/download_file.py`, via `requests`), which runs only when a required local model file is missing; the installed wheel bundles the OCR models under `rapidocr/models/`. A source review of the remaining entries in `backend/requirements.txt` found no phone-home or update-check paths in normal use. ONNX Runtime itself is still used locally for OCR inference; only its telemetry is disabled.
- **Tests:** `backend/tests/test_telemetry.py` asserts the environment guards and verifies that `disable_telemetry_events()` is invoked before the RapidOCR engine object is constructed.

## Where Glossaria stores its data

Glossaria is local-first. By default everything lives in **`backend/data/`** inside the project folder — on this machine that is `/data/code/Glossaria/backend/data`. Set `GLOSSARIA_DATA_DIR` to move it. The first-run guide’s **Your data** step and the setup API report the resolved paths actually in use, so you never have to guess.

| What | Location (default) | Notes |
| --- | --- | --- |
| Provider config & saved API keys | `backend/data/config.json` | Directory `0700`, file `0600`, gitignored. Holds provider base URLs/models, the active provider, the `onboarding_completed` setup flag, and keys saved through the UI. Keys supplied through environment variables are not written here. The API only ever returns a mask. |
| Translation history | `backend/data/glossaria.sqlite3` (+ `-wal`/`-shm` sidecars) | SQLite database with parsed source documents, translated output blocks, language/style settings, job state, and searchable text. No API keys are stored in it. |
| Uploaded documents and camera captures | Not written to the data folder | Parsed in memory for the active request. Extracted text and translations are stored in the history database when you translate. |
| Exports | Not stored by Glossaria | Generated on demand and sent to your browser as a download. |
| Browser preferences | This browser’s `localStorage` | Theme (`glossaria:theme`), default languages/style (`glossaria:prefs`), and glossary terms (`glossaria:glossary`). No API keys. |

To back up or reset, stop the app and copy or remove the data folder (or your `GLOSSARIA_DATA_DIR`). Removing it also clears the first-run flag, so the setup guide will appear again on the next start. Exports already downloaded and browser preferences are not affected by clearing the data folder.

## Limitations and notes

- **Local-first, not multi-user.** The default bind is `127.0.0.1`. If you expose it on a network (`GLOSSARIA_HOST=0.0.0.0` or a reverse proxy), add your own authentication: anyone who can reach the API can use saved keys, start translations, and read history. Do not expose it directly to the internet.
- **OCR and PDF structure are best-effort.** PDF heading/table detection is heuristic; OCR recognition errors are possible and flagged. PowerPoint/HTML/EPUB embedded images are flagged rather than OCR'd. DOCX headers, footers, footnotes, and comments are flagged when present.
- **RTF** is reduced to text paragraphs/list-marker heuristics; advanced RTF formatting is not preserved (a parsing note says so). ODT/PPTX/EPUB/RTF do not export back to their original binary formats.
- **Inline formatting is flattened.** Bold/italic/links inside paragraphs become text; block structure, tables, lists, code, and timestamps are preserved. Code blocks stay verbatim and are intentionally not translated (even comments).
- **PDF fonts:** WeasyPrint uses fonts installed on the machine; complex-script shaping depends on system font coverage (Pango handles shaping). If a target script has no installed font, the PDF may show fallback glyphs while DOCX/HTML/TXT exports remain intact.
- **Long documents:** progress is streamed per chunk/block (not token-by-token), and a provider call can take up to ~4 minutes. Large spreadsheets/CSVs have explicit row caps with warnings. Config defaults are 2,800 source characters per chunk and 700 characters of neighbor context; the API accepts `chunk_chars` (400–12,000) and `context_chars` (0–3,000) in `settings` if you want to tune them programmatically.
- **History is plain local content.** Source and translated text are stored in SQLite so search works. Clearing `backend/data` (or your `GLOSSARIA_DATA_DIR`) removes history, config, keys, and the first-run setup flag — back it up if you care about saved translations.
- **Test Connection consumes a small request** against the selected provider/model. It never logs or echoes the key.
