import test, { after, before } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('..', import.meta.url));
let vite;

before(async () => {
  vite = await createServer({
    root,
    appType: 'custom',
    logLevel: 'error',
    server: { middlewareMode: true, hmr: false },
  });
});

after(async () => {
  await vite?.close();
});

test('reading overlay shows unmistakable upload, OCR, and translation progress', async () => {
  const { ReadingOverlay, formatFileSize, readingCopy } = await vite.ssrLoadModule(
    '/src/components/ReadingOverlay.tsx',
  );
  assert.equal(readingCopy('image', 'reading').title, 'Running OCR on image…');
  assert.equal(readingCopy('pdf', 'reading').title, 'Reading PDF document…');
  assert.equal(readingCopy('document', 'translation').title, 'Preparing translation…');
  assert.equal(formatFileSize(1.5 * 1024 * 1024), '1.5 MB');

  const html = renderToStaticMarkup(
    React.createElement(ReadingOverlay, {
      filename: 'scan.png',
      size: 1.5 * 1024 * 1024,
      kind: 'image',
    }),
  );
  assert.match(html, /role="status"/);
  assert.match(html, /data-testid="reading-overlay"/);
  assert.match(html, /Running OCR on image…/);
  assert.match(html, /scan\.png/);
  assert.match(html, /1\.5 MB received/);
  assert.match(html, /aria-busy="true"/);
});

test('reading overlay shows the preparing-translation state', async () => {
  const { ReadingOverlay } = await vite.ssrLoadModule('/src/components/ReadingOverlay.tsx');
  const html = renderToStaticMarkup(
    React.createElement(ReadingOverlay, {
      filename: 'report.pdf',
      stage: 'translation',
    }),
  );
  assert.match(html, /Preparing translation…/);
  assert.match(html, /report\.pdf/);
});

function mobileHeaderProps(overrides = {}) {
  return {
    title: 'Fusilli agli asparagi e pancetta',
    meta: 'Markdown · 141 words',
    warnings: ['Page 1 was scanned; its text was extracted with OCR.'],
    languageSummary: 'IT→PT · Natural',
    languageSummaryLabel: 'Italian to Portuguese, Natural',
    settingsOpen: false,
    onToggleSettings: () => undefined,
    onNewTranslation: () => undefined,
    prefs: { sourceLanguage: 'it', targetLanguage: 'pt', style: 'natural' },
    languages: [
      { code: 'it', name: 'Italian', native: 'Italiano' },
      { code: 'pt', name: 'Portuguese', native: 'Português' },
    ],
    styles: [{ id: 'natural', name: 'Natural', description: 'Fluent prose.' }],
    onPrefsChange: () => undefined,
    glossaryCount: 2,
    onOpenGlossary: () => undefined,
    jobId: 'job-1',
    jobStatus: 'completed',
    starting: false,
    cancelling: false,
    retrying: false,
    allDone: true,
    translateDisabled: false,
    translateTitle: 'Translate again',
    onTranslate: () => undefined,
    onCancel: () => undefined,
    onRetryAll: () => undefined,
    ...overrides,
  };
}

test('mobile workspace header is compact and collapses settings by default', async () => {
  const { MobileWorkspaceHeader } = await vite.ssrLoadModule(
    '/src/components/MobileWorkspaceHeader.tsx',
  );
  const html = renderToStaticMarkup(React.createElement(MobileWorkspaceHeader, mobileHeaderProps()));
  assert.match(html, /data-testid="mobile-workspace-header"/);
  assert.match(html, /data-testid="mobile-settings-toggle"/);
  assert.match(html, /aria-expanded="false"/);
  assert.match(html, /IT→PT · Natural/);
  assert.match(html, /data-testid="mobile-new-translation"/);
  assert.match(html, />New</);
  assert.doesNotMatch(html, /parsing note/);
  assert.doesNotMatch(html, /data-testid="mobile-settings-panel"/);
});

test('mobile settings expand to language, style, glossary, and translate controls', async () => {
  const { MobileWorkspaceHeader } = await vite.ssrLoadModule(
    '/src/components/MobileWorkspaceHeader.tsx',
  );
  const html = renderToStaticMarkup(
    React.createElement(
      MobileWorkspaceHeader,
      mobileHeaderProps({ settingsOpen: true }),
    ),
  );
  assert.match(html, /aria-expanded="true"/);
  assert.match(html, /data-testid="mobile-settings-panel"/);
  assert.match(html, /aria-label="Source language"/);
  assert.match(html, /aria-label="Target language"/);
  assert.match(html, /aria-label="Translation style"/);
  assert.match(html, />Glossary/);
  assert.match(html, /Translate again/);
});

test('workspace renders the mobile header, reader tabs, and collapsed controls', async () => {
  const { Workspace } = await vite.ssrLoadModule('/src/components/Workspace.tsx');
  const { ToastProvider } = await vite.ssrLoadModule('/src/components/Toasts.tsx');
  const noop = () => undefined;
  const originalError = console.error;
  console.error = (...args) => {
    if (typeof args[0] === 'string' && args[0].includes('useLayoutEffect')) return;
    originalError(...args);
  };
  let html;
  try {
    html = renderToStaticMarkup(
      React.createElement(ToastProvider, null, React.createElement(Workspace, {
      doc: {
        format: 'md',
        filename: 'notes.md',
        title: 'Mobile title',
        blocks: [{ id: 'b0', type: 'paragraph', text: 'Hello', translatable: true, attrs: {} }],
        metadata: {
          format_label: 'Markdown',
          page_count: 1,
          page_count_estimated: false,
          word_count: 1,
          char_count: 5,
          block_count: 1,
          translatable_block_count: 1,
          table_count: 0,
        },
        warnings: ['A parsing note'],
        detected_language: 'en',
        detected_language_confidence: 1,
        default_export: 'md',
        source_data: null,
      },
      catalog: {
        languages: [
          { code: 'en', name: 'English', native: 'English' },
          { code: 'es', name: 'Spanish', native: 'Español' },
        ],
        styles: [{ id: 'natural', name: 'Natural', description: 'Fluent prose.' }],
        exportFormats: [
          {
            id: 'md',
            label: 'Markdown (.md)',
            extension: 'md',
            mime: 'text/markdown',
          },
        ],
        defaults: {},
      },
      prefs: { sourceLanguage: 'auto', targetLanguage: 'es', style: 'natural' },
      onPrefsChange: noop,
      glossaryCount: 0,
      providers: {
        active_provider: 'custom',
        providers: [{ id: 'custom', name: 'Custom', configured: true, active: true }],
      },
      outputBlocks: [],
      jobId: null,
      jobStatus: 'idle',
      jobError: null,
      outputTargetLanguage: null,
      progress: { runId: 0, chunkIndex: 0, chunkCount: 0, activeIndices: [] },
      starting: false,
      retrying: false,
      cancelling: false,
      onTranslate: noop,
      onCancel: noop,
      onRetryAll: noop,
      onRetryBlock: noop,
      onEditText: noop,
      onEditRows: noop,
      onOpenProviders: noop,
      onOpenGlossary: noop,
      onNewTranslation: noop,
      onPickFile: noop,
      onOpenCamera: noop,
      onOpenPaste: noop,
      })),
    );
  } finally {
    console.error = originalError;
  }
  assert.match(html, /data-testid="mobile-workspace-header"/);
  assert.match(html, /data-testid="mobile-settings-toggle"/);
  assert.match(html, /data-testid="mobile-new-translation"/);
  assert.match(html, /aria-label="Reader pane"/);
  assert.doesNotMatch(html, /data-testid="mobile-warnings-toggle"/);
  assert.match(html, /Mobile title/);
  assert.doesNotMatch(html, /data-testid="mobile-settings-panel"/);
  assert.match(html, /class="hidden h-11[^"]*md:flex/);
});

test('reading overlay renders determinate OCR progress bar and page counter', async () => {
  const { ReadingOverlay } = await vite.ssrLoadModule('/src/components/ReadingOverlay.tsx');
  const html = renderToStaticMarkup(
    React.createElement(ReadingOverlay, {
      filename: 'scanned_report.pdf',
      size: 460 * 1024,
      kind: 'pdf',
      progress: {
        stage: 'ocr',
        percent: 55,
        detail: 'OCR completed for 3 of 6 scanned pages…',
        currentPage: 3,
        totalPages: 6,
        ocrCompleted: 3,
        ocrTotal: 6,
      },
      onCancel: () => undefined,
    }),
  );
  assert.match(html, /role="progressbar"/);
  assert.match(html, /aria-valuenow="55"/);
  assert.match(html, /55%/);
  assert.match(html, /OCR scanning/);
  assert.match(html, /Scanning PDF pages…/);
  assert.match(html, /OCR page 3 of 6/);
  assert.match(html, /Cancel/);
});


test('workspace renders real-time word-weighted progress on both mobile and desktop', async () => {
  const { Workspace } = await vite.ssrLoadModule('/src/components/Workspace.tsx');
  const { ToastProvider } = await vite.ssrLoadModule('/src/components/Toasts.tsx');
  const noop = () => undefined;
  const originalError = console.error;
  console.error = (...args) => {
    if (typeof args[0] === 'string' && args[0].includes('useLayoutEffect')) return;
    originalError(...args);
  };
  const longBody = Array.from({ length: 97 }, (_, idx) => 'parola' + idx).join(' ');
  let html;
  try {
    html = renderToStaticMarkup(
      React.createElement(
        ToastProvider,
        null,
        React.createElement(Workspace, {
          doc: {
            format: 'pdf',
            filename: 'compendio.pdf',
            title: 'Compendio Casuale',
            blocks: [
              { id: 'b0', type: 'heading', text: 'Titolo breve uno', translatable: true, attrs: {} },
              { id: 'b1', type: 'paragraph', text: longBody, translatable: true, attrs: {} },
            ],
            metadata: {
              format_label: 'PDF document',
              page_count: 100,
              page_count_estimated: false,
              word_count: 100,
              char_count: 700,
              block_count: 2,
              translatable_block_count: 2,
              table_count: 0,
            },
            warnings: [],
            detected_language: 'it',
            default_export: 'pdf',
          },
          catalog: {
            languages: [
              { code: 'it', name: 'Italian', native: 'Italiano', rtl: false },
              { code: 'fr', name: 'French', native: 'Français', rtl: false },
            ],
            styles: [{ id: 'natural', name: 'Natural', description: 'Fluent prose' }],
            formats: [],
            exportFormats: [{ id: 'pdf', label: 'PDF (.pdf)', extension: 'pdf', mime: 'application/pdf' }],
          },
          prefs: { sourceLanguage: 'it', targetLanguage: 'fr', style: 'natural' },
          onPrefsChange: noop,
          glossaryCount: 0,
          providers: null,
          outputBlocks: [
            { id: 'b0', type: 'heading', text: 'Titre court un', translatable: true, attrs: {}, status: 'done', error: null },
            { id: 'b1', type: 'paragraph', text: '', translatable: true, attrs: {}, status: 'translating', error: null },
          ],
          jobId: 'job-live-1',
          jobStatus: 'running',
          jobError: null,
          outputTargetLanguage: 'fr',
          progress: {
            runId: 1,
            chunkIndex: 2,
            chunkCount: 10,
            activeIndices: [1],
            translatedWords: 45,
            totalTranslatableWords: 100,
            progressPercent: 45,
          },
          starting: false,
          retrying: false,
          cancelling: false,
          onTranslate: noop,
          onCancel: noop,
          onRetryAll: noop,
          onRetryBlock: noop,
          onEditText: noop,
          onEditRows: noop,
          onOpenProviders: noop,
          onOpenGlossary: noop,
          onNewTranslation: noop,
          onPickFile: noop,
          onOpenCamera: noop,
          onOpenPaste: noop,
        }),
      ),
    );
  } finally {
    console.error = originalError;
  }

  assert.match(html, /data-testid="mobile-progress-words">45 \/ 100 words</);
  assert.match(html, /data-testid="mobile-progress-percent">45%</);
  assert.match(html, /data-testid="desktop-progress-words">45 \/ 100 words</);
  assert.match(html, /data-testid="desktop-progress-percent">45%</);
});

test('computeTranslationPercent handles large docs, 99% running cap, and 0-word fallback', async () => {
  const { computeTranslationPercent, countWords } = await vite.ssrLoadModule('/src/lib/utils.ts');
  assert.equal(countWords('Compendio Casuale: édition 2026!'), 4);
  assert.equal(
    computeTranslationPercent({
      translatedWords: 4420,
      totalWords: 73595,
      doneBlocks: 12,
      totalBlocks: 400,
      status: 'running',
    }),
    6,
  );
  assert.equal(
    computeTranslationPercent({
      translatedWords: 73500,
      totalWords: 73595,
      doneBlocks: 399,
      totalBlocks: 400,
      status: 'running',
    }),
    99,
  );
  assert.equal(
    computeTranslationPercent({
      translatedWords: 73595,
      totalWords: 73595,
      doneBlocks: 400,
      totalBlocks: 400,
      status: 'completed',
    }),
    100,
  );
  assert.equal(
    computeTranslationPercent({
      translatedWords: 0,
      totalWords: 0,
      doneBlocks: 2,
      totalBlocks: 4,
      status: 'running',
    }),
    50,
  );
});
