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

test('new translation resets editor state and leaves a running job in the background', async () => {
  const { newTranslationSession } = await vite.ssrLoadModule('/src/lib/newTranslation.ts');
  const running = newTranslationSession('job-running', 'running');

  assert.equal(running.doc, null);
  assert.deepEqual(running.outputBlocks, []);
  assert.equal(running.jobId, null);
  assert.equal(running.jobStatus, 'idle');
  assert.equal(running.jobError, null);
  assert.equal(running.outputTargetLanguage, null);
  assert.deepEqual(running.progress, {
    runId: 0,
    chunkIndex: 0,
    chunkCount: 0,
    activeIndices: [],
    translatedWords: 0,
    totalTranslatableWords: 0,
    progressPercent: null,
  });
  assert.equal(running.backgroundJobId, 'job-running');

  const completed = newTranslationSession('job-complete', 'completed');
  assert.equal(completed.backgroundJobId, null);
  assert.equal(completed.doc, null);
});

test('the header brand is a new-translation button', async () => {
  const { Header } = await vite.ssrLoadModule('/src/components/Header.tsx');
  const html = renderToStaticMarkup(
    React.createElement(Header, {
      providers: null,
      theme: 'dark',
      onToggleTheme: () => undefined,
      onToggleSidebar: () => undefined,
      onOpenProviders: () => undefined,
      onNewTranslation: () => undefined,
    }),
  );

  assert.match(html, /aria-label="New translation — return to the upload screen"/);
  assert.match(html, />Glossaria</);
});

test('the sidebar shows a labeled New translation action above recent translations', async () => {
  const { Sidebar } = await vite.ssrLoadModule('/src/components/Sidebar.tsx');
  const noop = () => undefined;
  const html = renderToStaticMarkup(
    React.createElement(Sidebar, {
      tab: 'history',
      onTabChange: noop,
      providers: { active_provider: 'deepseek', providers: [] },
      onProvidersChange: noop,
      glossary: [],
      onGlossaryChange: noop,
      history: {
        items: [],
        total: 0,
        loading: false,
        query: '',
        onQueryChange: noop,
        activeId: null,
        openingId: null,
        onOpen: noop,
        onRequestDelete: noop,
      },
      languages: [],
      onNewTranslation: noop,
    }),
  );

  const newTranslationAt = html.indexOf('aria-label="New translation"');
  const recentAt = html.indexOf('Recent translations');
  assert.ok(newTranslationAt >= 0, 'expected a labeled New translation button');
  assert.ok(recentAt > newTranslationAt, 'expected New translation above Recent translations');
});

test('active single-document history ID persists and clears independently of queue state', async () => {
  const { loadActiveJobId, saveActiveJobId, loadActiveBatchId, saveActiveBatchId } = await vite.ssrLoadModule('/src/lib/storage.ts');
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  const map = new Map();
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: (key) => map.get(key) ?? null,
      setItem: (key, value) => map.set(key, value),
      removeItem: (key) => map.delete(key),
    },
  });
  try {
    saveActiveJobId('job');
    saveActiveBatchId('batch');
    assert.equal(loadActiveJobId(), 'job');
    saveActiveJobId(null);
    assert.equal(loadActiveJobId(), null);
    assert.equal(loadActiveBatchId(), 'batch');
  } finally {
    if (original) Object.defineProperty(globalThis, 'localStorage', original);
    else delete globalThis.localStorage;
  }
});
