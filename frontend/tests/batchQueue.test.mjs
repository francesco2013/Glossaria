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

function catalog() {
  return {
    languages: [
      { code: 'en', name: 'English', native: 'English' },
      { code: 'fr', name: 'French', native: 'Français' },
    ],
    styles: [{ id: 'natural', name: 'Natural', description: 'Fluent prose.' }],
    exportFormats: [{ id: 'md', label: 'Markdown (.md)', extension: 'md', mime: 'text/markdown' }],
    defaults: {},
  };
}

function item(overrides = {}) {
  return {
    item_id: overrides.item_id || 'item-1',
    index: overrides.index ?? 0,
    position: (overrides.index ?? 0) + 1,
    filename: overrides.filename || 'doc.md',
    title: overrides.title || 'Document',
    format: overrides.format || 'md',
    size: overrides.size ?? 1024,
    state: overrides.state || 'completed',
    error: overrides.error || null,
    job_id: overrides.job_id ?? null,
    history_id: overrides.history_id ?? null,
    translated_blocks: overrides.translated_blocks ?? 0,
    total_translatable_blocks: overrides.total_translatable_blocks ?? 0,
    total_blocks: overrides.total_blocks ?? 1,
    chunk_count: overrides.chunk_count ?? 0,
    progress: overrides.progress ?? 0,
  };
}

function batchSummary(overrides = {}) {
  const documents = overrides.documents || [];
  const completed = documents.filter((doc) => doc.state === 'completed').length;
  const failed = documents.filter((doc) => doc.state === 'failed').length;
  const cancelled = documents.filter((doc) => doc.state === 'cancelled').length;
  return {
    batch_id: overrides.batch_id || 'batch-1',
    id: overrides.batch_id || 'batch-1',
    title: overrides.title || 'My queue',
    status: overrides.status || 'running',
    error: overrides.error ?? null,
    run_id: overrides.run_id ?? 1,
    documents,
    total_documents: documents.length,
    current_index: overrides.current_index ?? 1,
    current_item_id: overrides.current_item_id ?? documents[0]?.item_id ?? null,
    completed_documents: completed,
    failed_documents: failed,
    cancelled_documents: cancelled,
    pending_documents: documents.filter((doc) => ['queued', 'parsing', 'translating'].includes(doc.state)).length,
    translated_blocks: documents.reduce((sum, doc) => sum + doc.translated_blocks, 0),
    total_translatable_blocks: documents.reduce((sum, doc) => sum + doc.total_translatable_blocks, 0),
    provider: 'deepseek',
    model: 'deepseek-chat',
    target_language: 'fr',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  };
}

function historyRecord(id, title, sourceText, translatedText) {
  return {
    id,
    title,
    status: 'completed',
    source_language: 'en',
    target_language: 'fr',
    style: 'natural',
    provider: 'deepseek',
    model: 'deepseek-chat',
    source_format: 'md',
    default_export: 'md',
    word_count: 4,
    char_count: sourceText.length,
    page_count: 1,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    excerpt_source: sourceText,
    excerpt_translated: translatedText,
    settings: {
      provider: 'deepseek',
      model: 'deepseek-chat',
      source_language: 'auto',
      target_language: 'fr',
      style: 'natural',
      glossary: [],
    },
    document: {
      format: 'md',
      filename: `${id}.md`,
      title,
      blocks: [{ id: 'b0', type: 'paragraph', text: sourceText, translatable: true, attrs: {} }],
      metadata: {
        format_label: 'Markdown',
        page_count: 1,
        page_count_estimated: false,
        word_count: 4,
        char_count: sourceText.length,
        block_count: 1,
        translatable_block_count: 1,
        table_count: 0,
      },
      warnings: [],
      detected_language: 'en',
      detected_language_confidence: 1,
      default_export: 'md',
      source_data: null,
    },
    output_blocks: [
      {
        id: 'b0',
        type: 'paragraph',
        text: translatedText,
        translatable: true,
        attrs: {},
        status: 'done',
        error: null,
      },
    ],
    error: null,
  };
}

function renderQuiet(element) {
  const originalError = console.error;
  console.error = (...args) => {
    if (typeof args[0] === 'string' && args[0].includes('useLayoutEffect')) return;
    originalError(...args);
  };
  try {
    return renderToStaticMarkup(element);
  } finally {
    console.error = originalError;
  }
}

test('multi-file selection keeps mixed formats, sizes, and the single-file shortcut', async () => {
  const { queuedFileFromFile, shouldQueueFiles } = await vite.ssrLoadModule('/src/lib/queuedFiles.ts');
  const files = [
    new File(['# Guide\n\nHello'], 'guide.md', { type: 'text/markdown' }),
    new File([new Uint8Array(2048)], 'sheet.xlsx'),
    new File(['1\n00:00:01,000 --> 00:00:02,000\nHi\n'], 'captions.srt'),
  ];
  const queued = files.map((file, index) => queuedFileFromFile(file, `queued-${index}`));
  assert.deepEqual(
    queued.map((entry) => entry.name),
    ['guide.md', 'sheet.xlsx', 'captions.srt'],
  );
  assert.deepEqual(
    queued.map((entry) => entry.format),
    ['Markdown', 'Excel', 'SubRip'],
  );
  assert.equal(queued[1].size, 2048);
  assert.equal(queued[0].id, 'queued-0');
  assert.equal(shouldQueueFiles(0, 1), false, 'a single file keeps the direct flow');
  assert.equal(shouldQueueFiles(0, 2), true, 'multiple files become a queue');
  assert.equal(shouldQueueFiles(1, 1), true, 'adding to a queue keeps queueing');
});

test('createBatch uploads every selected file and exportDocument can target a batch', async () => {
  const { api } = await vite.ssrLoadModule('/src/lib/api.ts');
  const files = [
    new File(['# One'], 'one.md', { type: 'text/markdown' }),
    new File(['Two'], 'two.txt', { type: 'text/plain' }),
  ];
  const settings = {
    provider: 'deepseek',
    source_language: 'auto',
    target_language: 'fr',
    style: 'natural',
    glossary: [],
  };
  const originalFetch = globalThis.fetch;
  let captured = null;
  try {
    globalThis.fetch = async (url, init) => {
      captured = { url, init };
      return new Response(
        JSON.stringify({ batch_id: 'b-1', id: 'b-1', status: 'running' }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      );
    };
    await api.createBatch(files, settings, 'Mixed queue');
    assert.equal(captured.url, 'api/batches');
    assert.equal(captured.init.method, 'POST');
    const form = captured.init.body;
    assert.ok(form instanceof FormData);
    assert.deepEqual(
      form.getAll('files').map((file) => file.name),
      ['one.md', 'two.txt'],
    );
    assert.equal(JSON.parse(form.get('settings')).target_language, 'fr');
    assert.equal(form.get('title'), 'Mixed queue');

    let exportBody = null;
    globalThis.fetch = async (_url, init) => {
      exportBody = JSON.parse(init.body);
      return new Response(new Blob(['# translated']), {
        status: 200,
        headers: {
          'X-Glossaria-Filename': encodeURIComponent('queue-fr.md'),
          'content-type': 'text/markdown',
        },
      });
    };
    const result = await api.exportDocument({
      format: 'md',
      batch_id: 'b-1',
      title: 'Mixed queue',
      target_language: 'fr',
    });
    assert.equal(exportBody.format, 'md');
    assert.equal(exportBody.batch_id, 'b-1');
    assert.equal(exportBody.document, undefined);
    assert.equal(result.filename, 'queue-fr.md');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('empty state shows the selected multi-document queue with add and remove controls', async () => {
  const { EmptyState } = await vite.ssrLoadModule('/src/components/EmptyState.tsx');
  const noop = () => undefined;
  const html = renderToStaticMarkup(
    React.createElement(EmptyState, {
      catalog: catalog(),
      onPickFile: noop,
      onOpenCamera: noop,
      onOpenPaste: noop,
      onParseSample: noop,
      onDropFiles: noop,
      queue: [
        { id: 'q1', name: 'guide.md', size: 1024, format: 'Markdown' },
        { id: 'q2', name: 'sheet.xlsx', size: 2048, format: 'Excel' },
      ],
      onRemoveQueuedFile: noop,
      onAddFiles: noop,
      onClearQueue: noop,
      onRunQueue: noop,
    }),
  );
  assert.match(html, /data-testid="file-queue"/);
  assert.match(html, /2 documents queued/);
  assert.match(html, /guide\.md/);
  assert.match(html, /sheet\.xlsx/);
  assert.match(html, /Markdown/);
  assert.match(html, /Excel/);
  assert.match(html, /Queued/);
  assert.match(html, /1\.0 KB/);
  assert.match(html, /2\.0 KB/);
  assert.match(html, /Add files/);
  assert.match(html, /Translate 2 documents/);
  assert.match(html, /aria-label="Remove guide\.md"/);
  assert.match(html, /aria-label="Remove sheet\.xlsx"/);
  assert.match(html, /data-testid="empty-state"/);
});

test('batch queue panel renders live states, progress, errors, and retry controls', async () => {
  const { BatchQueuePanel, overallBatchProgress } = await vite.ssrLoadModule(
    '/src/components/QueuePanels.tsx',
  );
  const noop = () => undefined;
  const documents = [
    item({ item_id: 'a', index: 0, title: 'Alpha', state: 'completed', progress: 100, history_id: 'job-a' }),
    item({
      item_id: 'b',
      index: 1,
      title: 'Beta',
      state: 'translating',
      translated_blocks: 1,
      total_translatable_blocks: 2,
      progress: 50,
      history_id: 'job-b',
    }),
    item({ item_id: 'c', index: 2, title: 'Gamma', state: 'queued', progress: 0 }),
  ];
  const runningBatch = batchSummary({ status: 'running', documents, current_index: 2 });
  const runningHtml = renderToStaticMarkup(
    React.createElement(BatchQueuePanel, {
      batch: runningBatch,
      viewItemId: null,
      onSelectItem: noop,
      onCancelBatch: noop,
      onCancelItem: noop,
      onRetryItem: noop,
      onRetryFailed: noop,
    }),
  );
  assert.match(runningHtml, /Queue running/);
  assert.match(runningHtml, /Document 2 of 3/);
  assert.match(runningHtml, /2 completed|1 completed/);
  assert.match(runningHtml, /1 completed · 0 failed/);
  assert.match(runningHtml, />Completed</);
  assert.match(runningHtml, />Translating</);
  assert.match(runningHtml, />Queued</);
  assert.match(runningHtml, /1\/2/);
  assert.match(runningHtml, /Cancel queue/);
  assert.match(runningHtml, /aria-label="Cancel Beta"/);
  assert.doesNotMatch(runningHtml, /aria-label="Cancel Alpha"/);
  assert.equal(overallBatchProgress(runningBatch), 50);

  const failedDocuments = [
    item({ item_id: 'a', index: 0, title: 'Alpha', state: 'completed', progress: 100, history_id: 'job-a' }),
    item({
      item_id: 'b',
      index: 1,
      title: 'Beta',
      state: 'failed',
      error: 'Provider rejected the key',
      history_id: 'job-b',
    }),
    item({
      item_id: 'c',
      index: 2,
      title: 'Gamma',
      state: 'cancelled',
      error: null,
      job_id: null,
      history_id: null,
    }),
  ];
  const failedBatch = batchSummary({ status: 'partial', documents: failedDocuments, error: '1 of 3 documents failed.' });
  const failedHtml = renderToStaticMarkup(
    React.createElement(BatchQueuePanel, {
      batch: failedBatch,
      viewItemId: 'b',
      onSelectItem: noop,
      onCancelBatch: noop,
      onCancelItem: noop,
      onRetryItem: noop,
      onRetryFailed: noop,
    }),
  );
  assert.match(failedHtml, /Queue finished with some failures/);
  assert.match(failedHtml, /Retry failed \(2\)/);
  assert.match(failedHtml, /<details[^>]*data-testid="batch-queue"/);
  assert.match(failedHtml, /2\/3 completed|1\/3 completed/);
  assert.doesNotMatch(failedHtml, /<details[^>]*\sopen[\s>]/);
  assert.match(failedHtml, /Provider rejected the key/);
  assert.match(failedHtml, /aria-label="Retry Beta"/);
  assert.match(failedHtml, /aria-label="Retry Gamma"/);
  assert.doesNotMatch(failedHtml, /Cancel queue/);
});

test('workspace renders the combined batch result, compact navigation, and single-document view', async () => {
  const { Workspace } = await vite.ssrLoadModule('/src/components/Workspace.tsx');
  const { ToastProvider } = await vite.ssrLoadModule('/src/components/Toasts.tsx');
  const noop = () => undefined;
  const first = item({
    item_id: 'a',
    index: 0,
    title: 'Alpha document',
    state: 'completed',
    progress: 100,
    history_id: 'job-a',
    translated_blocks: 1,
    total_translatable_blocks: 1,
  });
  const second = item({
    item_id: 'b',
    index: 1,
    title: 'Beta document',
    state: 'completed',
    progress: 100,
    history_id: 'job-b',
    translated_blocks: 1,
    total_translatable_blocks: 1,
  });
  const third = item({
    item_id: 'c',
    index: 2,
    title: 'Gamma document',
    state: 'failed',
    error: 'Gamma could not be parsed.',
    history_id: null,
    progress: 0,
  });
  const batch = batchSummary({
    status: 'partial',
    documents: [first, second, third],
    error: '1 of 3 documents failed.',
  });
  const results = {
    a: historyRecord('job-a', 'Alpha document', 'Alpha source', 'Alpha translated'),
    b: historyRecord('job-b', 'Beta document', 'Beta source', 'Beta translated'),
  };
  const props = {
    batch,
    results,
    viewItemId: null,
    onSelectItem: noop,
    onCancelBatch: noop,
    onCancelItem: noop,
    onRetryItem: noop,
    onRetryFailed: noop,
    cancelling: false,
    retrying: false,
    onNewTranslation: noop,
    catalog: catalog(),
    providers: {
      active_provider: 'deepseek',
      providers: [{ id: 'deepseek', name: 'DeepSeek', configured: true, active: true }],
    },
  };

  const combinedHtml = renderQuiet(
    React.createElement(ToastProvider, null, React.createElement(Workspace, props)),
  );
  assert.match(combinedHtml, /data-testid="batch-workspace"/);
  assert.match(combinedHtml, /data-testid="batch-queue"/);
  assert.match(combinedHtml, /data-testid="batch-combined-result"/);
  assert.match(combinedHtml, /aria-label="Document view"/);
  assert.match(combinedHtml, /All documents/);
  assert.match(combinedHtml, /aria-label="Enter reading mode"/);
  assert.doesNotMatch(combinedHtml, /data-testid="batch-jump-navigation"/);
  assert.equal((combinedHtml.match(/data-testid="batch-document-section"/g) || []).length, 2);
  assert.match(combinedHtml, /Alpha document/);
  assert.match(combinedHtml, /Beta document/);
  assert.ok(
    combinedHtml.indexOf('data-document-id="a"') < combinedHtml.indexOf('data-document-id="b"'),
  );
  assert.equal((combinedHtml.match(/data-block-side="target"/g) || []).length, 2);
  assert.doesNotMatch(combinedHtml, /data-testid="batch-single-document"/);
  assert.match(combinedHtml, /Gamma could not be parsed\./);
  assert.match(combinedHtml, /3 documents/);
  assert.match(combinedHtml, /1 failed/);

  const singleHtml = renderQuiet(
    React.createElement(
      ToastProvider,
      null,
      React.createElement(Workspace, { ...props, viewItemId: 'b' }),
    ),
  );
  assert.match(singleHtml, /data-testid="batch-single-document"/);
  assert.match(singleHtml, /data-document-id="b"/);
  assert.match(singleHtml, /aria-label="Original document"/);
  assert.match(singleHtml, /aria-label="Translated document"/);
  assert.equal((singleHtml.match(/data-block-side="source"/g) || []).length, 1);
  assert.equal((singleHtml.match(/data-block-side="target"/g) || []).length, 1);
  assert.doesNotMatch(singleHtml, /data-document-id="a"/);
});

test('quick export follows the current view and never substitutes another document', async () => {
  const { quickExportDocumentId } = await vite.ssrLoadModule('/src/components/ExportMenu.tsx');
  const docs = [
    { itemId: 'a', jobId: 'job-a', title: 'Alpha', state: 'completed' },
    { itemId: 'b', jobId: 'job-b', title: 'Beta', state: 'failed' },
    { itemId: 'c', jobId: null, title: 'Gamma', state: 'failed' },
  ];
  assert.equal(quickExportDocumentId(docs, null), 'a');
  assert.equal(quickExportDocumentId(docs, 'b'), 'b');
  assert.equal(quickExportDocumentId(docs, 'c'), '');
  assert.equal(quickExportDocumentId(docs, 'a'), 'a');
});

test('history exposes one way back to each saved document queue', async () => {
  const { HistoryPanel } = await vite.ssrLoadModule('/src/components/HistoryPanel.tsx');
  const noop = () => undefined;
  const items = [
    { ...historyRecord('a', 'Alpha', 'source', 'translation'), batch_id: 'batch-1' },
    { ...historyRecord('b', 'Beta', 'source', 'translation'), batch_id: 'batch-1' },
    historyRecord('c', 'Standalone', 'source', 'translation'),
  ];
  const html = renderQuiet(React.createElement(HistoryPanel, {
    items, total: items.length, loading: false, query: '', onQueryChange: noop,
    languages: catalog().languages, activeId: null, openingId: null,
    onOpen: noop, onOpenBatch: noop, onRequestDelete: noop,
  }));
  assert.equal((html.match(/Open document queue/g) || []).length, 1);
  assert.match(html, /Alpha/);
  assert.match(html, /Beta/);
  assert.match(html, /Standalone/);
});

test('retrying an earlier document keeps the active queue position accurate', async () => {
  const { BatchQueuePanel } = await vite.ssrLoadModule('/src/components/QueuePanels.tsx');
  const noop = () => undefined;
  const documents = [
    item({ item_id: 'a', index: 0, title: 'First', state: 'translating', translated_blocks: 14, total_translatable_blocks: 48, progress: 29 }),
    item({ item_id: 'b', index: 1, title: 'Second', state: 'completed', progress: 100 }),
    item({ item_id: 'c', index: 2, title: 'Third', state: 'completed', progress: 100 }),
  ];
  const batch = batchSummary({ status: 'running', documents, current_index: 1, current_item_id: 'a' });
  const html = renderToStaticMarkup(React.createElement(BatchQueuePanel, {
    batch, viewItemId: null, onSelectItem: noop, onCancelBatch: noop,
    onCancelItem: noop, onRetryItem: noop, onRetryFailed: noop,
  }));
  assert.match(html, /Document 1 of 3/);
  assert.doesNotMatch(html, /Document 3 of 3/);
});

test('a document with zero translated blocks displays a single failure summary', async () => {
  const { Workspace } = await vite.ssrLoadModule('/src/components/Workspace.tsx');
  const { ToastProvider } = await vite.ssrLoadModule('/src/components/Toasts.tsx');
  const noop = () => undefined;
  const failed = item({
    item_id: 'a', title: 'Failed document', state: 'failed',
    error: 'The provider timed out.', history_id: 'job-a',
  });
  const result = historyRecord('job-a', 'Failed document', 'Source paragraph', '');
  result.status = 'partial';
  result.output_blocks[0].status = 'error';
  result.output_blocks[0].error = failed.error;
  const props = {
    batch: batchSummary({ status: 'error', documents: [failed], error: failed.error }),
    results: { a: result }, viewItemId: null, onSelectItem: noop,
    onCancelBatch: noop, onCancelItem: noop, onRetryItem: noop, onRetryFailed: noop,
    cancelling: false, retrying: false, onNewTranslation: noop,
    catalog: catalog(), providers: null,
  };
  const combined = renderQuiet(React.createElement(ToastProvider, null, React.createElement(Workspace, props)));
  assert.match(combined, /No completed documents yet/);
  assert.doesNotMatch(combined, /This block could not be translated/);
  const individual = renderQuiet(React.createElement(ToastProvider, null, React.createElement(Workspace, { ...props, viewItemId: 'a' })));
  assert.match(individual, /This document could not be completed/);
  assert.match(individual, /The provider timed out/);
  assert.doesNotMatch(individual, /This block could not be translated/);
});
