<h1 align="center">Glossaria</h1>

<p align="center"><strong>Local-first document translation that keeps every heading, table, and timestamp in place.</strong></p>

<p align="center">
  <img src="docs/media/badge-python-fastapi.svg" alt="Python / FastAPI" height="28">
  &nbsp;
  <img src="docs/media/badge-react-typescript.svg" alt="React / TypeScript" height="28">
  &nbsp;
  <img src="docs/media/badge-local-first.svg" alt="Local-First" height="28">
  &nbsp;
  <img src="docs/media/badge-document-formats.svg" alt="15+ document formats" height="28">
</p>

<p align="center">
  <a href="docs/media/hero-workspace-dark.png">
    <img src="docs/media/hero-workspace-dark.png" alt="Glossaria's split-pane translation workspace in dark mode, with a synthetic field guide translated from English into Spanish." width="100%">
  </a>
</p>

<p align="center">
  <a href="docs/media/demo.mp4">
    <img src="docs/media/demo.gif" alt="Animated walkthrough: uploading a DOCX sample, watching the reading overlay, translating it block by block, switching sidebar tabs, and opening the export menu." width="900">
  </a>
</p>
<p align="center"><em>Upload a document, watch live block-by-block translation, and export in the original format &mdash; <a href="docs/media/demo.mp4">watch the 18-second MP4</a>.</em></p>

<p align="center">
  <a href="#what-glossaria-does">What it does</a> ·
  <a href="#visual-gallery">Visual gallery</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#supported-formats">Formats</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

## What Glossaria Does

Most translation tools see a page and return a wall of text. Glossaria reads the page as a structure first: headings, paragraphs, list items, tables, code, quotes, localization keys, and timestamped subtitle cues become typed blocks. Those blocks are translated with context, streamed back into an editable split pane, and exported in a clean format — without flattening the document.

### Parse without flattening

- **17 input formats** — PDF with OCR fallback, DOCX, ODT, PPTX, XLSX/CSV, Markdown, HTML, EPUB, RTF, SRT/VTT subtitles, JSON/YAML/PO localization files, and images.
- **Mobile camera capture** — take a photo from the home screen or workspace toolbar. On HTTPS/localhost Glossaria opens a live camera with shutter, preview, retake, and front/rear switching; on plain HTTP it falls back to the device's native camera input.
- **Fast local OCR** — scanned PDF pages, images, and camera captures go through a tuned, multi-worker RapidOCR + ONNX Runtime pool (parallel per-page OCR, direct pixmap-to-array rendering, margin trimming, and native-text page skipping). Optional Tesseract support is available for wider script coverage.
- **Structure kept by design** — code blocks stay verbatim and are skipped by translation; tables, lists, quote blocks, and subtitle timestamps are reassembled in the output.
- **Real-time word-weighted progress** — both desktop and mobile progress bars stream live translated word counts and monotonic word-weighted percentages as chunks generate, rather than jumping by raw block counts.

### Bring your own engine

- **Four provider modes** — DeepSeek, OpenRouter, xAI, and Custom / Local for any OpenAI-compatible endpoint (Ollama, LM Studio, vLLM, a local on-demand server, a gateway, etc.).
- **Local cold starts** — point the Custom / Local provider at a self-hosted OpenAI-compatible server that loads its model on the first request and sleeps after idle. Generous connect/read timeouts, live model loading, and a cold-start hint are built in.
- **Managed in the app** — add, replace, or clear keys, refresh live model lists, test a connection, and switch the active provider from the Providers panel. The current provider is pinned at the top, with hosted and local choices grouped below.
- **Keys stay local** — saved keys go to a gitignored `config.json` with `0600` permissions inside a `0700` directory. The API only returns a mask, and keys never enter history, exports, or logs. Environment variables can provide keys when no saved key exists.

#### Local / OpenAI-compatible configuration

The Custom / Local provider can point at an on-demand OpenAI-compatible server that loads its model on the first request (often 20–60 seconds) and shuts down after idle. Configure its defaults through environment variables before starting Glossaria; they are only defaults, so a URL or model saved from the Providers panel still takes precedence.

The variable names below are kept for backward compatibility with existing Strata deployments. Configs that used the old standalone Strata provider are migrated into Custom / Local automatically.

| Variable | Purpose |
| --- | --- |
| `GLOSSARIA_STRATA_URL` | Default base URL for Custom / Local (for example `http://192.0.2.10:8090/v1`). If unset, the local provider keeps its default localhost URL. |
| `GLOSSARIA_STRATA_MODEL` | Default model ID, preselected for the local provider in the Providers panel and setup wizard. |
| `GLOSSARIA_STRATA_LABEL` | Optional display label for the local provider. |
| `GLOSSARIA_STRATA_API_KEY` | Optional bearer key, sent only when set. It is masked by the API and never logged. |
| `GLOSSARIA_STRATA_TIMEOUT` | Optional read-timeout override in seconds. Defaults to 600 s; the connect timeout is 20 s. |

The Custom / Local provider uses a 20 s connect timeout and a 600 s read timeout for model listing, connection tests, and translations. Other providers keep their normal timeouts. Use **Load models** in Providers or the setup wizard to fetch the live list from `GET {base}/models`; the first request may show *Starting local model, this can take up to a minute...*. If the host is asleep or still starting, Glossaria reports that the local endpoint is unreachable or still starting.

Example environment values (placeholders only):

```bash
GLOSSARIA_STRATA_URL=http://192.0.2.10:8090/v1
GLOSSARIA_STRATA_MODEL=example-local-model
GLOSSARIA_STRATA_LABEL=Desk GPU
GLOSSARIA_STRATA_API_KEY=
GLOSSARIA_STRATA_TIMEOUT=600
```

For a systemd unit, use `Environment=` lines with the same names, for example `Environment=GLOSSARIA_STRATA_URL=http://192.0.2.10:8090/v1` and `Environment=GLOSSARIA_STRATA_MODEL=example-local-model`. Keep any real key in a protected environment file or credential store rather than in committed files.

### Translate with editorial control

- **Automatic language detection** — the source defaults to **Auto**. Every parse detects the language and confidence (for example, `Auto-detected · Spanish (100%)`) and passes it into the translation prompt. Choosing a specific source language overrides detection.
- **83 target languages and 5 registers** — Natural, Formal, Technical, Literary, and Concise.
- **Glossary enforcement** — keep terminology consistent with source → target pairs, or mark a term as *do not translate*.
- **Live block streaming** — structure-aware chunks arrive over SSE; the progress strip reports blocks and chunks and offers Cancel. Retry any failed block or all unfinished blocks.
- **Start over cleanly** — a labeled **New translation** action in the sidebar and workspace toolbar, plus the Glossaria brand link, returns to the upload screen. Saved history stays in the sidebar, and a running translation continues in the background if you leave it.
- **Multi-document queue** — select or drop several documents at once (mixed formats are fine). They are queued and translated one after another, with per-document status and overall progress (document N of M, completed/failed counts). A failed document records its error and the queue moves on; cancel a single document or the rest of the queue, and retry failed documents or blocks later.
- **Complete batch results** — when the queue finishes, a compact summary bar lists every document and its status. Read the combined translation in order with document headings and jump navigation, or open any single document on its own. Export one document or the whole batch.
- **Resilient translation recovery** — smarter chunking, retries, and partial-block recovery reduce untranslated blocks with slow local models or rate-limited providers, and queue state survives a page refresh or SSE reconnect.
- **Comfortable mobile reading** — on narrow screens the document title, a compact language/tone/glossary settings toggle, and a compact **New** button replace the desktop control stack. Parsing notices and queue details collapse into a single-line summary pill instead of stacked cards, reader tabs and copy/export actions stay at hand with 44px touch targets, and the Original/Translation text gets most of the viewport.
- **Real-time intake & OCR progress** — uploading a file or photo shows a centered loading card with real upload percentage, live per-page PDF/OCR progress (e.g. **OCR page 3 of 6**), a determinate progress bar driven by SSE with automatic polling fallback, and a **Cancel** action.
- **Synchronized split-pane editing** — hover a block to highlight its counterpart, scroll the panes together, and click any translated block to refine it inline. Edits auto-save. Copy single blocks or the whole document.
- **Format-preserving export** — the original uploaded file is retained per translation job and rebuilt in place. DOCX keeps page setup, styles, inline run formatting, tables, headers/footers, footnotes, text boxes, and images; EPUB keeps its package, CSS, fonts, images, inline markup, navigation, and NCX; PDF keeps pages, images, vector graphics, and backgrounds while replacing text in its original boxes with embedded Unicode fonts; TXT/Markdown and other formats keep their own layout and structure.

### Keep it local, finish anywhere

- **Searchable local history** — every translation is stored in SQLite; search across titles, original text, and translated text, then reopen, edit, or delete with confirmation.
- **Seventeen clean export formats** — `.docx`, `.odt`, `.pptx`, `.pdf`, `.epub`, `.md`, `.txt`, `.html`, `.json`, `.yaml`, `.po`, `.rtf`, `.srt`, `.vtt`, `.xlsx`, `.csv`, and image output, with the original format selected by default.
- **Partial exports stay complete** — unfinished, failed, or cancelled blocks keep their original text while translated blocks are substituted in place.
- **First-run setup guide** — a five-step wizard on first launch covers engine choice, key entry, connection testing, local data paths, and your first document. Reopen it from **Providers → Open the step-by-step setup guide**.
- **Editorial themes, local fonts** — a deep-charcoal dark theme with warm gold accents and a clean light theme, using locally bundled Newsreader, Inter, and JetBrains Mono.

> **Local by design.** There are no accounts, no cloud sync, and no analytics. API keys live on this machine, history is a local SQLite file, and ONNX Runtime's native 1DS telemetry is disabled before any model loads — via `ORT_DISABLE_TELEMETRY=1` and a guarded `disable_telemetry_events()` call at backend startup.

## Visual Gallery

| Workspace — dark | Workspace — light |
| :---: | :---: |
| [![Dark workspace](docs/media/hero-workspace-dark.png)](docs/media/hero-workspace-dark.png) | [![Light workspace](docs/media/workspace-light.png)](docs/media/workspace-light.png) |
| **Block-for-block in the dark.** A synthetic DOCX field guide translated into Spanish across two chunks, with headings, paragraphs, a quote, lists, and a table aligned side by side. | **The same session in daylight.** The light editorial theme keeps long reading and editing sessions comfortable. |

| Providers & keys | Glossary & history |
| :---: | :---: |
| [![Provider overview](docs/media/providers-setup.png)](docs/media/providers-setup.png) | [![Glossary and history](docs/media/features-glossary-history.png)](docs/media/features-glossary-history.png) |
| **Cloud and local engines.** DeepSeek, OpenRouter, xAI, and Custom / Local (any OpenAI-compatible endpoint, including on-demand cold-start servers) are managed in one panel. The current provider is pinned at the top; keys stay local and are masked. | **Terminology and a searchable library.** Enforce glossary terms, then reopen, search, edit, or delete past translations from the local history drawer. |

| Upload & reading progress | Mobile reader |
| :---: | :---: |
| [![Reading document overlay](docs/media/upload-progress.png)](docs/media/upload-progress.png) | <a href="docs/media/mobile-reader.png"><img src="docs/media/mobile-reader.png" alt="Glossaria's mobile reader showing a large Spanish translation pane with compact collapsible language and style controls." width="260"></a> |
| **Clear intake.** A centered progress card names the current step and the file being read. | **A reader first.** The translation gets the screen; language, style, and glossary controls stay compact and collapsible. |

*All screenshots and the demo use the built-in Custom / Local provider pointed at a local OpenAI-compatible mock endpoint, with a synthetic DOCX and Markdown sample. The local provider is shown with documentation-only placeholder values. No hosted model, real API key, or personal document was used.*

## Quick Start

**Prerequisites**

- **Python 3.11+** (tested on 3.13)
- **Node.js 18+ / npm** for the first frontend build
- **Pango / HarfBuzz** libraries for PDF export (everything else works without them)

<details>
<summary>System packages for PDF export and optional OCR</summary>

**PDF export (WeasyPrint)**

- Debian / Ubuntu: `sudo apt-get install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b`
- macOS: `brew install pango`
- Windows: install the Pango/GTK runtime (for example via MSYS2) and put its `bin` folder on `PATH`.

**OCR**

RapidOCR + ONNX Runtime are installed from `backend/requirements.txt` and ship with OCR models, so scanned pages and images work out of the box. For wider language coverage, install Tesseract and `pytesseract`; Glossaria prefers Tesseract when both are present. Use `GLOSSARIA_OCR_LANGS` to configure Tesseract language packs.

</details>

**Launch**

```bash
# from the project root
./start.sh
# → open http://127.0.0.1:8000
```

`start.sh` is the single production path. On first run it creates `.venv`, installs `backend/requirements.txt`, runs `npm ci` for the frontend, builds the React app, and serves the API and UI from one Uvicorn process. Later runs skip work that is already up to date. The first browser visit opens the five-step setup guide; later you can reopen it from **Providers**.

Set `GLOSSARIA_HOST` / `GLOSSARIA_PORT` to change the bind address, and optionally copy `.env.example` to `.env` for data-dir, OCR, CORS, or provider-key configuration (`.env` is gitignored). By default, config and history live in `backend/data/`; set `GLOSSARIA_DATA_DIR` to move them.

The built UI uses relative asset and API URLs, so it can be served under a subpath such as `/glossaria/`. Configure the reverse proxy to strip that prefix when forwarding to Glossaria's backend.

**Tests**

```bash
# install runtime and pinned test tooling
.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt

cd backend
../.venv/bin/pytest -q        # 125 tests

cd ../frontend
npm run typecheck
npm test
npm run build
```

## Architecture

```text
upload / paste / camera photo
             │
             ▼
   parser registry (PDF + OCR, DOCX, ODT, PPTX, XLSX, Markdown, HTML, EPUB, RTF, subtitles, JSON/YAML/PO, images)
             │  ParsedDocument: typed blocks + metadata + warnings
             ▼
   structure-aware chunker ──► provider adapter (DeepSeek · OpenRouter · xAI · Custom / Local)
             │  SSE block stream (chunk_start · block · done)
             ▼
   editable output blocks ──► local SQLite history
             │
             ▼
   exporters: DOCX · ODT · PPTX · PDF · EPUB · Markdown · TXT · HTML · JSON · YAML · PO · RTF · SRT · VTT · XLSX · CSV · Image
```

| Layer | Where it lives | Responsibility |
| --- | --- | --- |
| API & jobs | `backend/app/main.py`, `backend/app/services/` | FastAPI app, setup and provider endpoints, SSE job streaming, SQLite history |
| Parsers | `backend/app/parsers/` | Format detection, structure extraction, OCR fallback, typed blocks |
| Translation | `backend/app/translators/` | Context-aware chunking, prompts, provider HTTP client, block engine |
| Interface | `frontend/src/` | React + TypeScript + Tailwind workspace, camera capture, setup guide, SSE client |
| Local state | `backend/data/` | `config.json` (keys, providers, setup flag; `0600`), `glossaria.sqlite3`, and retained originals under `sources/` |

Interactive FastAPI docs are available at `/docs` while the server is running. The backend test suite covers parsing, chunking, providers, exporters, jobs, history, setup, language detection, telemetry guards, and more; the frontend test suite covers new-translation navigation, mobile workspace controls, and the provider overview, and the frontend is type-checked with `tsc`.

## Supported Formats

| Input | What Glossaria preserves |
| --- | --- |
| **PDF** `.pdf` | Text blocks, font-size/bold heading heuristics, detectable tables, page numbers; scanned pages use OCR |
| **Word** `.docx` | Headings, paragraphs, lists, tables, quotes, monospace/code paragraphs, headers/footers, footnotes, and text boxes |
| **OpenDocument** `.odt` | Headings, paragraphs, lists, tables, title/page metadata |
| **PowerPoint** `.pptx` | Slide titles, bullets with levels, tables, speaker notes; pictures/charts are flagged |
| **Excel / CSV** `.xlsx`, `.xlsm`, `.csv`, `.tsv` | Sheet tables, cached values, headers, delimiter sniffing, row caps with warnings |
| **Markdown** `.md`, `.markdown`, `.mdown` | Headings, lists, tables, quotes, fenced code, YAML front matter |
| **HTML** `.html`, `.htm`, `.xhtml` | Headings, paragraphs, nested lists, tables/captions, `<pre>` code, quotes; scripts/styles dropped |
| **EPUB / RTF** `.epub`, `.rtf` | EPUB chapters in spine order plus nav/NCX labels; RTF paragraphs and list heuristics (advanced RTF formatting is flagged) |
| **Subtitles** `.srt`, `.vtt` | Cue text and timestamps normalized to `HH:MM:SS.mmm`; cue tags cleaned |
| **Localization** `.json`, `.yaml`, `.yml`, `.po`, `.pot` | Key paths, string leaves, PO contexts; nesting kept for reconstruction |
| **Plain text** `.txt`, `.text`, `.log` | Paragraphs and heuristic bullet/numbered lists |
| **Images & camera** `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff`, `.gif` + mobile capture | Local OCR paragraphs and an OCR-accuracy note |
| **Exports** | Original format by default: `.docx`, `.odt`, `.pptx`, `.pdf`, `.epub`, `.md`, `.txt`, `.html`, `.json`, `.yaml`, `.po`, `.rtf`, `.srt`, `.vtt`, `.xlsx`, `.csv`, and images |

The default export uses the original document format and reconstructs from the retained source file. Use the chevron in **Export** to choose another format. Partial translations can be exported at any time; unfinished blocks keep their original text. PDF exports rebuild a readable translated layout when scanned pages, rotated text, or text that cannot fit safely in the original layout would otherwise be omitted. The export notice indicates when the page layout may differ.

## Good to Know

- **Local-first, not multi-user.** The default bind is `127.0.0.1`. If you expose it on a network, add authentication: anyone who can reach the API can use saved keys, start translations, and read history.
- **Camera context.** In-app live camera capture requires HTTPS or localhost. Over plain HTTP (for example, a phone on your LAN) Glossaria uses the native camera input instead.
- **OCR and PDF structure are best-effort.** Heading/table detection is heuristic and OCR errors are possible. Inline emphasis is flattened; code blocks are intentionally not translated.
- **Your data, your reset.** Extracted text and translations land in `backend/data/glossaria.sqlite3`, and the original uploaded file is retained under `backend/data/sources/` so format-preserving export can rebuild it. Deleting a translation removes its retained original. Remove the data folder (or `GLOSSARIA_DATA_DIR`) to reset history, config, keys, and the first-run flag; back it up first if you want to keep saved translations.
- **Keys are write-only from the UI.** Test Connection sends a small request to the selected provider/model and consumes a few tokens. Saved keys are never echoed back by the API.

<p align="center"><sub>Glossaria — a local document atelier.</sub></p>
