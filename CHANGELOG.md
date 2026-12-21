# Changelog

All notable changes to Glossaria are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.5.0] - 2026-12-21

### Added
- Real-time, word-weighted translation progress across backend and frontend:
  - Backend now tracks `translated_words`, `total_translatable_words`, and `progress_percent` on translation jobs, SSE events (`job`, `progress`, `chunk_start`, `block`, `block_error`, `chunk_done`, `done`), and multi-document batch queue items.
  - OpenAI-compatible SSE streaming (`stream: true` with automatic `application/json` fallback) emits throttled mid-chunk `progress` events while tokens generate, excluding reasoning `<think>` blocks, JSON keys, and unit IDs so word counts tick smoothly in real time even on long chapters or local models.
  - Mobile and desktop progress strips now display live translated word counts alongside accurate word-weighted percentages (e.g. `4,420 / 73,595 words · 6%`) using tabular numerals.

### Changed
- Translation progress percentages are now weighted by translatable source words instead of raw block counts, excluding skipped/verbatim code blocks so progress reaches 100% cleanly, staying strictly monotonic during active runs, capping at 99% until all blocks finish, and preserving already-translated words without double-counting on retries.

## [1.4.0] - 2026-12-21

### Added
- Asynchronous parse job endpoints (`POST /api/parse/jobs`, `GET /api/parse/jobs/{job_id}`, `GET /api/parse/jobs/{job_id}/events`, `POST /api/parse/jobs/{job_id}/cancel`) streaming real-time, monotonic document and per-page OCR progress over SSE (`X-Accel-Buffering: no`) with polling support and clean cancellation.
- Determinate upload and OCR progress bar in `ReadingOverlay` showing live percentage, active stage (`Uploading`, `Local processing`, `OCR scanning`, `Finalizing`), per-page counters (e.g. `OCR page 3 of 6`), and a **Cancel** button.

### Changed
- Substantially accelerated scanned PDF OCR (~4.8x faster on 4-core CPUs) by pooling tuned RapidOCR/ONNX Runtime workers across CPU cores (`intra_op_num_threads=1` per worker, CPU memory arena enabled, `Det.limit_type="max"` at `736` px, `Rec.rec_batch_num=16`, orientation classifier skipped by default), rendering scanned pages at 150 DPI directly into NumPy arrays without PNG encode/decode overhead, trimming large white margins, and preserving deterministic page order.
- Frontend single-file uploads now track real upload bytes via `XMLHttpRequest` (`0–15%`) and live backend parsing/OCR progress (`15–100%`) via SSE with automatic polling fallback for mobile browsers and buffered reverse proxies.


## [1.3.1] - 2026-12-20

### Removed
- Removed the amber "parsing note" warning banner from the desktop and mobile translation views.
- Image OCR no longer adds a generic "Text was extracted from the image with OCR..." warning.

## [1.3.0] - 2026-12-20

### Added

- Multi-document selection from the file picker and drag-and-drop on every
  upload entry point, with mixed formats in one selection.
- Sequential queue with per-document states (queued, parsing, translating,
  completed, failed, cancelled), overall progress, cancel-one / cancel-rest,
  and retry for failed documents.
- Combined batch view with document headings and jump navigation, per-document
  view, a batch summary, and single-document or whole-batch export.

### Changed

- Redesigned the mobile workspace so the translated text starts near the top:
  queue details and errors collapse into a compact summary bar, duplicate
  document lists were removed, and header controls no longer clip.
- Improved chunking, translation prompts, and provider retry handling to reduce
  untranslated blocks, and made queue/history state recover after a refresh.
- PDF exports rebuild a readable translated layout when scanned pages, rotated
  text, or overflowing text would otherwise be left out.
- `start.sh` preserves and rebuilds an unusable virtual environment after a
  Python upgrade.

### Fixed

- Queue, SSE, cancellation, history, and export edge cases found during a full
  hands-on review; fewer re-renders while streaming.
- Security-gate cleanup: non-cryptographic MD5 calls are marked
  `usedforsecurity=False`, and fake test API keys were replaced with synthetic
  placeholders.

## [1.2.0] - 2026-12-20

### Added

- Redesigned the Providers overview. The current provider is pinned at the top
  with a checked, clearly labeled selected state; inactive providers are grouped
  under **Hosted APIs** and **Local / OpenAI-compatible**, with a one-click
  **Select** action on each card.
- Refreshed the README media with new desktop and mobile screenshots, an
  upload-progress capture, the updated provider overview, and a new MP4/GIF
  walkthrough.

### Changed

- Folded the standalone Strata provider into **Custom / Local**. Cold-start
  timeouts, hints, live model loading, and the existing `GLOSSARIA_STRATA_*`
  environment defaults now apply to the local provider.
- Existing configs that used the old `strata` provider are migrated into
  **Custom / Local** automatically.
- The provider overview now opens compact, expanding the current provider
  automatically only when it still needs setup.

### Removed

- The separate Strata provider card and preset. There is now one
  OpenAI-compatible local option instead of two.

### Fixed

- Environment-sourced API keys now show the exact environment variable they
  came from in the Providers and setup screens.

## [1.1.0] - 2026-12-19

### Added

- Redesigned mobile reader with a large translation area, compact collapsible
  language/style/glossary controls, reader tabs, and 44px touch targets.
- Unmistakable upload and document-reading progress overlay covering reading,
  OCR, and preparing-translation states.
- Format-preserving export that rebuilds the original uploaded file in place,
  including DOCX, ODT, PPTX, PDF, EPUB, HTML, XLSX, JSON/YAML/PO, RTF, and text
  formats.
- **New translation** navigation in the sidebar, workspace toolbar, and brand
  link, with running translations continuing in the background.
- Mobile camera capture, automatic language detection, and local storage path
  documentation in the first-run setup guide.
- Strata local on-demand provider with environment defaults, live model
  loading, and cold-start handling.
- README rebuild with real screenshots and an animated demo.

### Changed

- Compacted the sidebar **New translation** button and improved the mobile
  workspace toolbar.
- Pinned dependencies and hardened the deployment setup.

### Fixed

- Disabled ONNX Runtime native telemetry across the app and tests.

## [1.0.0] - 2026-12-19

### Added

- Initial local-first release with structure-aware parsing for PDF (including
  OCR), DOCX, ODT, PPTX, XLSX/CSV, Markdown, HTML, EPUB, RTF, subtitles,
  localization files, plain text, and images.
- Context-aware chunked translation with live streaming, editable blocks,
  automatic language detection, glossary enforcement, 80+ target languages,
  and five registers.
- DeepSeek, OpenRouter, xAI, and Custom / Local OpenAI-compatible providers,
  with local key storage, masking, connection tests, and per-provider model
  selection.
- Searchable local SQLite history, synchronized split-pane editing, ten export
  formats, and dark/light editorial themes with locally bundled fonts.
