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

function provider(overrides) {
  return {
    id: 'deepseek',
    name: 'DeepSeek',
    description: 'Hosted model API.',
    base_url: 'https://api.deepseek.com/v1',
    default_base_url: 'https://api.deepseek.com/v1',
    base_url_editable: false,
    api_key_required: true,
    env_vars: ['DEEPSEEK_API_KEY'],
    homepage: '',
    default_models: ['deepseek-chat'],
    default_model: 'deepseek-chat',
    model: 'deepseek-chat',
    has_api_key: true,
    api_key_masked: '••••••••1234',
    key_origin: 'config',
    configured: true,
    cold_start: false,
    kind: 'cloud',
    active: false,
    ...overrides,
  };
}

function providerState(activeId) {
  return {
    active_provider: activeId,
    config_warning: null,
    onboarding_completed: true,
    providers: [
      provider({ id: 'deepseek', name: 'DeepSeek', active: activeId === 'deepseek' }),
      provider({
        id: 'openrouter',
        name: 'OpenRouter',
        base_url: 'https://openrouter.ai/api/v1',
        default_base_url: 'https://openrouter.ai/api/v1',
        model: 'openrouter/auto',
        default_model: 'openrouter/auto',
        default_models: ['openrouter/auto'],
        env_vars: ['OPENROUTER_API_KEY'],
        active: activeId === 'openrouter',
      }),
      provider({
        id: 'xai',
        name: 'xAI',
        base_url: 'https://api.x.ai/v1',
        default_base_url: 'https://api.x.ai/v1',
        model: 'grok-3-mini',
        default_model: 'grok-3-mini',
        default_models: ['grok-3-mini'],
        env_vars: ['XAI_API_KEY'],
        active: activeId === 'xai',
      }),
      provider({
        id: 'custom',
        name: 'Custom / Local',
        description: 'Any OpenAI-compatible endpoint.',
        base_url: 'http://localhost:11434/v1',
        default_base_url: 'http://localhost:11434/v1',
        base_url_editable: true,
        api_key_required: false,
        env_vars: ['GLOSSARIA_CUSTOM_API_KEY'],
        default_models: ['qwen2.5'],
        default_model: 'qwen2.5',
        model: 'qwen2.5',
        has_api_key: false,
        api_key_masked: null,
        key_origin: null,
        configured: true,
        cold_start: true,
        kind: 'local',
        active: activeId === 'custom',
      }),
    ],
  };
}

async function renderPanel(activeId) {
  const { ProvidersPanel } = await vite.ssrLoadModule('/src/components/ProvidersPanel.tsx');
  const { ToastProvider } = await vite.ssrLoadModule('/src/components/Toasts.tsx');
  return renderToStaticMarkup(
    React.createElement(
      ToastProvider,
      null,
      React.createElement(ProvidersPanel, {
        state: providerState(activeId),
        onChange: () => undefined,
      }),
    ),
  );
}

test('the current provider is shown once at the top, clearly selected', async () => {
  const html = await renderPanel('custom');

  assert.match(html, /data-testid="active-provider-section"/);
  assert.match(html, /Current provider/);
  assert.match(html, /data-testid="provider-card-custom"[^>]*data-active="true"/);
  assert.match(html, /Selected/);
  assert.equal((html.match(/data-testid="provider-card-custom"/g) || []).length, 1);
  assert.ok(html.indexOf('Current provider') < html.indexOf('Switch provider'));
  assert.ok(html.indexOf('data-testid="active-provider-section"') < html.indexOf('Switch provider'));
  assert.match(html, /Hosted APIs/);
  assert.doesNotMatch(html, /Local \/ OpenAI-compatible/); // the local card is already the current provider
  assert.doesNotMatch(html, /Strata/);
});

test('remaining providers are grouped, with local kept as one option', async () => {
  const html = await renderPanel('deepseek');

  assert.match(html, /data-testid="provider-card-deepseek"[^>]*data-active="true"/);
  assert.match(html, /Switch provider/);
  assert.match(html, /Hosted APIs/);
  assert.match(html, /Local \/ OpenAI-compatible/);
  assert.match(html, /data-testid="provider-card-custom" data-active="false"/);
  assert.match(html, /aria-label="Select Custom \/ Local"/);
  assert.match(html, /aria-label="Select OpenRouter"/);
  assert.doesNotMatch(html, /aria-label="Select DeepSeek"/); // the current provider has no Select button
  assert.equal((html.match(/data-testid="provider-card-custom"/g) || []).length, 1);
  assert.ok(
    html.indexOf('data-testid="active-provider-section"') <
      html.indexOf('data-testid="provider-card-custom"'),
  );
  assert.doesNotMatch(html, /Strata/);
});
