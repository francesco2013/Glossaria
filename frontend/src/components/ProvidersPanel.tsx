import { useEffect, useMemo, useState } from 'react';
import {
  Check,
  CheckCircle2,
  ChevronDown,
  Cloud,
  Eye,
  EyeOff,
  HardDrive,
  KeyRound,
  Link2,
  Lock,
  PlugZap,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  XCircle,
} from 'lucide-react';
import type { ProviderInfo, ProvidersState, TestProviderResponse } from '../types';
import { api } from '../lib/api';
import { keyOriginMeta, keyOriginSourceLabel } from '../lib/keyOrigin';
import { cn } from '../lib/utils';
import { useToast } from './Toasts';
import { Spinner } from './ui';

interface ProvidersPanelProps {
  state: ProvidersState;
  onChange: (next: ProvidersState) => void;
  onOpenSetup?: () => void;
}

function errorText(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return 'Something went wrong. Please try again.';
}

const LOCAL_COLD_START_HINT = 'Starting local model, this can take up to a minute...';

function isLocalProvider(provider: ProviderInfo): boolean {
  return provider.kind === 'local' || provider.id === 'custom';
}

export function ProvidersPanel({ state, onChange, onOpenSetup }: ProvidersPanelProps) {
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const activeProvider = state.providers.find((provider) => provider.active) || null;
  const otherProviders = state.providers.filter((provider) => !provider.active);
  const hostedProviders = otherProviders.filter((provider) => !isLocalProvider(provider));
  const localProviders = otherProviders.filter(isLocalProvider);

  useEffect(() => {
    if (!activeProvider || activeProvider.configured) return;
    setExpanded((current) => {
      if (current.has(activeProvider.id)) return current;
      const next = new Set(current);
      next.add(activeProvider.id);
      return next;
    });
  }, [activeProvider?.id, activeProvider?.configured]);

  function toggle(providerId: string) {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(providerId)) next.delete(providerId);
      else next.add(providerId);
      return next;
    });
  }

  function renderProvider(provider: ProviderInfo) {
    return (
      <ProviderCard
        key={provider.id}
        provider={provider}
        active={provider.active}
        expanded={expanded.has(provider.id)}
        onToggle={() => toggle(provider.id)}
        onChange={onChange}
      />
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="px-4 pb-3 pt-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-display text-[22px] font-medium leading-none tracking-[-0.01em] text-ink">
            Providers &amp; keys
          </h2>
          <Lock className="h-4 w-4 text-faint" />
        </div>
        <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">
          The current provider is always shown at the top. Choose another to switch engines; keys stay on this
          machine and are never shown again after saving.
        </p>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
        {state.config_warning ? (
          <div className="mb-3 rounded-xl border border-warning/25 bg-warning/[0.07] px-3 py-2.5 text-[11px] leading-relaxed text-warning">
            {state.config_warning}
          </div>
        ) : null}

        {activeProvider ? (
          <div className="mb-4" data-testid="active-provider-section">
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="section-label">Current provider</span>
              <span className="text-[10px] text-faint">Used for new translations</span>
            </div>
            {renderProvider(activeProvider)}
          </div>
        ) : null}

        {otherProviders.length > 0 ? (
          <div>
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="section-label">Switch provider</span>
              <span className="text-[10px] text-faint">{otherProviders.length} available</span>
            </div>

            {hostedProviders.length > 0 ? (
              <div className="mb-3.5">
                <div className="mb-2 flex items-center gap-1.5">
                  <Cloud className="h-3.5 w-3.5 text-faint" aria-hidden="true" />
                  <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted">
                    Hosted APIs
                  </span>
                </div>
                <div className="flex flex-col gap-2.5">{hostedProviders.map(renderProvider)}</div>
              </div>
            ) : null}

            {localProviders.length > 0 ? (
              <div className="mb-3.5">
                <div className="mb-2 flex items-center gap-1.5">
                  <HardDrive className="h-3.5 w-3.5 text-faint" aria-hidden="true" />
                  <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted">
                    Local / OpenAI-compatible
                  </span>
                </div>
                <div className="flex flex-col gap-2.5">{localProviders.map(renderProvider)}</div>
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="mt-4 flex items-start gap-2 rounded-xl border border-border/70 bg-panel/40 px-3 py-2.5 text-[10.5px] leading-relaxed text-faint">
          <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" />
          <p>
            Saved keys are written to a local, gitignored <code className="font-mono">config.json</code> with{' '}
            <code className="font-mono">0600</code> permissions. The API only returns the masked value above, and
            keys never enter history, exports, or logs.
          </p>
        </div>

        {onOpenSetup ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm mt-3 w-full"
            onClick={onOpenSetup}
          >
            <Sparkles className="h-3.5 w-3.5" />
            Open the step-by-step setup guide
          </button>
        ) : null}
      </div>
    </div>
  );
}

interface ProviderCardProps {
  provider: ProviderInfo;
  active: boolean;
  expanded: boolean;
  onToggle: () => void;
  onChange: (next: ProvidersState) => void;
}

function ProviderCard({ provider, active, expanded, onToggle, onChange }: ProviderCardProps) {
  const { toast } = useToast();
  const [modelDraft, setModelDraft] = useState(provider.model);
  const [baseDraft, setBaseDraft] = useState(provider.base_url);
  const [models, setModels] = useState<string[]>(provider.default_models);
  const [modelsSource, setModelsSource] = useState<'suggested' | 'live' | 'fallback'>('suggested');
  const [modelsWarning, setModelsWarning] = useState<string | null>(null);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [editingKey, setEditingKey] = useState(false);
  const [keyDraft, setKeyDraft] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [saving, setSaving] = useState<'model' | 'key' | 'clear' | 'activate' | null>(null);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestProviderResponse | null>(null);

  useEffect(() => {
    setModelDraft(provider.model);
    setBaseDraft(provider.base_url);
  }, [provider.model, provider.base_url]);

  const baseDirty = provider.base_url_editable && baseDraft.trim() !== provider.base_url;
  const modelDirty = modelDraft.trim() !== provider.model;
  const dirty = baseDirty || modelDirty;
  const busy = saving !== null;

  const modelSuggestions = useMemo(() => {
    const set = new Set<string>([...provider.default_models, ...models, provider.model]);
    if (modelDraft.trim()) set.add(modelDraft.trim());
    return Array.from(set).filter(Boolean);
  }, [provider.default_models, provider.model, models, modelDraft]);

  const datalistId = `glossaria-models-${provider.id}`;

  async function refreshModels() {
    setModelsLoading(true);
    setModelsWarning(null);
    try {
      const result = await api.fetchModels(provider.id, {
        ...(provider.base_url_editable ? { base_url: baseDraft.trim() } : {}),
        ...(modelDraft.trim() ? { model: modelDraft.trim() } : {}),
        ...(keyDraft.trim() ? { api_key: keyDraft.trim() } : {}),
      });
      setModels(result.models);
      setModelsSource(result.source);
      setModelsWarning(result.warning || null);
      if (result.source === 'live') {
        toast({
          kind: 'success',
          title: `Loaded ${result.models.length} live model${result.models.length === 1 ? '' : 's'}`,
          description: `${provider.name}'s model list is now available in the picker.`,
        });
      }
    } catch (error) {
      setModels(provider.default_models);
      setModelsSource('fallback');
      setModelsWarning(errorText(error));
    } finally {
      setModelsLoading(false);
    }
  }

  async function saveModel() {
    if (!dirty || !modelDraft.trim() || busy) return;
    setSaving('model');
    try {
      const next = await api.updateProvider(provider.id, {
        model: modelDraft.trim(),
        ...(provider.base_url_editable ? { base_url: baseDraft.trim() } : {}),
      });
      onChange(next);
      setTestResult(null);
      toast({ kind: 'success', title: `${provider.name} updated`, description: 'The model selection was saved.' });
    } catch (error) {
      toast({ kind: 'error', title: 'Could not save provider', description: errorText(error) });
    } finally {
      setSaving(null);
    }
  }

  async function saveKey() {
    const key = keyDraft.trim();
    if (!key || busy) {
      if (!key) toast({ kind: 'warning', title: 'Enter an API key first' });
      return;
    }
    setSaving('key');
    try {
      const next = await api.updateProvider(provider.id, { api_key: key });
      onChange(next);
      setKeyDraft('');
      setShowKey(false);
      setEditingKey(false);
      setTestResult(null);
      toast({ kind: 'success', title: 'API key saved locally', description: 'The key is write-only from this page.' });
    } catch (error) {
      toast({ kind: 'error', title: 'Could not save the API key', description: errorText(error) });
    } finally {
      setSaving(null);
    }
  }

  async function clearKey() {
    if (busy) return;
    setSaving('clear');
    try {
      const next = await api.updateProvider(provider.id, { clear_api_key: true });
      onChange(next);
      setKeyDraft('');
      setEditingKey(false);
      setTestResult(null);
      const updated = next.providers.find((item) => item.id === provider.id);
      if (updated?.has_api_key && keyOriginMeta(updated.key_origin).fromEnvironment) {
        toast({
          kind: 'info',
          title: 'Saved key removed',
          description: `Still using the key from ${provider.env_vars[0] || 'the environment'}.`,
        });
      } else {
        toast({ kind: 'info', title: 'API key cleared', description: `${provider.name} is no longer configured.` });
      }
    } catch (error) {
      toast({ kind: 'error', title: 'Could not clear the API key', description: errorText(error) });
    } finally {
      setSaving(null);
    }
  }

  async function testConnection() {
    if (testing) return;
    setTesting(true);
    setTestResult(null);
    try {
      const result = await api.testProvider(provider.id, {
        ...(provider.base_url_editable ? { base_url: baseDraft.trim() } : {}),
        ...(modelDraft.trim() ? { model: modelDraft.trim() } : {}),
        ...(keyDraft.trim() ? { api_key: keyDraft.trim() } : {}),
      });
      setTestResult(result);
    } catch (error) {
      setTestResult({ ok: false, message: errorText(error) });
    } finally {
      setTesting(false);
    }
  }

  async function activate() {
    if (active || busy) return;
    setSaving('activate');
    try {
      const next = await api.activateProvider(provider.id);
      onChange(next);
      toast({ kind: 'success', title: `${provider.name} is now the active provider` });
    } catch (error) {
      toast({ kind: 'error', title: 'Could not activate provider', description: errorText(error) });
    } finally {
      setSaving(null);
    }
  }

  function startKeyEdit() {
    setEditingKey(true);
    setKeyDraft('');
    setShowKey(false);
    setTestResult(null);
  }

  const keyOrigin = keyOriginMeta(provider.key_origin);
  const keySourceLabel = keyOriginSourceLabel(provider);

  return (
    <section
      className={cn(
        'card overflow-hidden transition-colors',
        active && 'border-accent/50 bg-accent/[0.025] shadow-[0_0_0_1px_rgb(var(--accent)/0.12)]',
      )}
      data-testid={`provider-card-${provider.id}`}
      data-active={active ? 'true' : 'false'}
      aria-current={active ? 'true' : undefined}
    >
      <div className="flex items-center gap-2 px-3.5 py-3">
        <button
          type="button"
          className="flex min-w-0 flex-1 items-center gap-2.5 text-left transition-colors"
          onClick={onToggle}
          aria-expanded={expanded}
        >
          <span
            className={cn(
              'flex h-4 w-4 shrink-0 items-center justify-center rounded-full border transition-colors',
              active ? 'border-accent bg-accent text-accentink' : 'border-border bg-panel',
            )}
            aria-hidden="true"
          >
            {active ? <Check className="h-2.5 w-2.5" strokeWidth={3} /> : null}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[13px] font-semibold leading-none text-ink">{provider.name}</span>
              {active ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-accent/30 bg-accent/10 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-[0.12em] text-accent">
                  <Check className="h-2.5 w-2.5" strokeWidth={3} />
                  Selected
                </span>
              ) : null}
              {!provider.configured ? (
                <span className="rounded-full border border-warning/25 bg-warning/10 px-1.5 py-0.5 text-[9px] font-medium text-warning">
                  {provider.api_key_required ? 'key needed' : 'setup needed'}
                </span>
              ) : null}
            </div>
            <p className="mt-1 truncate font-mono text-[10.5px] text-faint">{provider.model}</p>
          </div>
          <ChevronDown
            className={cn('h-4 w-4 shrink-0 text-faint transition-transform duration-200', expanded && 'rotate-180')}
          />
        </button>
        {!active ? (
          <button
            type="button"
            className="btn btn-secondary btn-xs shrink-0"
            onClick={activate}
            disabled={busy}
            aria-label={`Select ${provider.name}`}
            title={`Use ${provider.name} for new translations`}
          >
            {saving === 'activate' ? <Spinner className="h-3 w-3" /> : null}
            Select
          </button>
        ) : null}
      </div>

      {expanded ? (
        <div className="space-y-3.5 border-t border-border/70 px-3.5 pb-3.5 pt-3.5">
          <p className="text-[11px] leading-relaxed text-muted">{provider.description}</p>

          <div>
            <div className="mb-1.5 flex items-center justify-between gap-2">
              <label className="section-label" htmlFor={`base-url-${provider.id}`}>
                Base URL
              </label>
              {provider.base_url_editable ? (
                <span className="text-[10px] text-faint">OpenAI-compatible · /v1 added automatically</span>
              ) : (
                <span className="inline-flex items-center gap-1 text-[10px] text-faint">
                  <Lock className="h-2.5 w-2.5" />
                  fixed
                </span>
              )}
            </div>
            {provider.base_url_editable ? (
              <input
                id={`base-url-${provider.id}`}
                className="input-sm font-mono text-[11px]"
                value={baseDraft}
                onChange={(event) => {
                  setBaseDraft(event.target.value);
                  setTestResult(null);
                }}
                placeholder={
                  provider.cold_start ? 'Enter the local server URL' : 'http://localhost:11434/v1'
                }
                spellCheck={false}
                autoComplete="off"
              />
            ) : (
              <div className="flex items-start gap-1.5 rounded-lg border border-border/70 bg-panel2/50 px-2.5 py-2 font-mono text-[10.5px] leading-relaxed text-muted">
                <Link2 className="mt-0.5 h-3 w-3 shrink-0 text-faint" />
                <span className="break-all">{provider.base_url}</span>
              </div>
            )}
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between gap-2">
              <label className="section-label" htmlFor={`model-${provider.id}`}>
                Model
              </label>
              <button
                type="button"
                className="inline-flex items-center gap-1 text-[10.5px] font-medium text-faint transition-colors hover:text-accent disabled:opacity-50"
                onClick={refreshModels}
                disabled={modelsLoading || (provider.cold_start && !baseDraft.trim())}
                title="Load the provider's live model list"
              >
                {modelsLoading ? (
                  <Spinner className="h-3 w-3" />
                ) : (
                  <RefreshCw className="h-3 w-3" />
                )}
                {provider.cold_start ? 'Load models' : 'Refresh models'}
              </button>
            </div>
            <input
              id={`model-${provider.id}`}
              list={datalistId}
              className="input-sm font-mono text-[11.5px]"
              value={modelDraft}
              onChange={(event) => {
                setModelDraft(event.target.value);
                setTestResult(null);
              }}
              placeholder={provider.default_model}
              spellCheck={false}
              autoComplete="off"
            />
            <datalist id={datalistId}>
              {modelSuggestions.map((model) => (
                <option key={model} value={model} />
              ))}
            </datalist>
            {provider.cold_start && (modelsLoading || testing) ? (
              <p className="mt-1 flex items-center gap-1.5 text-[10px] leading-relaxed text-accent">
                <Spinner className="h-3 w-3" />
                {LOCAL_COLD_START_HINT}
              </p>
            ) : null}
            <p className="mt-1 text-[10px] leading-relaxed text-faint">
              {modelsWarning ? (
                <span className="text-warning">{modelsWarning}</span>
              ) : modelsSource === 'live' ? (
                `${models.length} live model${models.length === 1 ? '' : 's'} loaded · type any ID to override.`
              ) : (
                'Pick a suggested model or type any model ID.'
              )}
            </p>
          </div>

          <div>
            <div className="mb-1.5 flex items-center gap-1.5">
              <KeyRound className="h-3 w-3 text-faint" />
              <span className="section-label">API key</span>
              {!provider.api_key_required ? (
                <span className="text-[10px] text-faint">optional</span>
              ) : null}
            </div>

            {provider.has_api_key && !editingKey ? (
              <div className="rounded-xl border border-border/80 bg-panel2/55 px-2.5 py-2.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="break-all font-mono text-[11px] leading-relaxed text-ink">
                    {provider.api_key_masked}
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-full bg-success/10 px-1.5 py-0.5 text-[9px] font-medium text-success">
                    <CheckCircle2 className="h-2.5 w-2.5" />
                    saved
                  </span>
                </div>
                <p className="mt-1 text-[10px] text-faint">{keySourceLabel}</p>
                <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                  <button type="button" className="btn btn-secondary btn-xs" onClick={startKeyEdit} disabled={busy}>
                    {keyOrigin.editLabel}
                  </button>
                  {keyOrigin.canClear ? (
                    <button
                      type="button"
                      className="btn btn-ghost btn-xs px-2 text-faint hover:text-danger"
                      onClick={clearKey}
                      disabled={busy}
                      title="Remove the saved key from the local config"
                    >
                      {saving === 'clear' ? <Spinner className="h-3 w-3" /> : 'Clear key'}
                    </button>
                  ) : null}
                </div>
              </div>
            ) : !provider.has_api_key && !editingKey && !provider.api_key_required ? (
              <div className="flex items-center justify-between gap-2 rounded-xl border border-dashed border-border bg-panel2/35 px-2.5 py-2">
                <span className="text-[10.5px] leading-relaxed text-faint">No key needed for local endpoints.</span>
                <button type="button" className="btn btn-secondary btn-xs" onClick={startKeyEdit}>
                  Add key
                </button>
              </div>
            ) : (
              <div className="space-y-2">
                <div className="relative">
                  <input
                    type={showKey ? 'text' : 'password'}
                    className="input-sm pr-9 font-mono text-[11.5px]"
                    value={keyDraft}
                    onChange={(event) => {
                      setKeyDraft(event.target.value);
                      setTestResult(null);
                    }}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') void saveKey();
                      if (event.key === 'Escape' && provider.has_api_key) {
                        setEditingKey(false);
                        setKeyDraft('');
                        setShowKey(false);
                      }
                    }}
                    placeholder={
                      provider.has_api_key
                        ? 'Paste the new key to replace the saved one'
                        : provider.api_key_required
                          ? 'Paste your API key'
                          : 'Paste an API key (optional)'
                    }
                    autoComplete="new-password"
                    autoCapitalize="off"
                    spellCheck={false}
                    aria-label={`${provider.name} API key`}
                  />
                  <button
                    type="button"
                    className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-faint transition-colors hover:bg-panel2 hover:text-ink"
                    onClick={() => setShowKey((value) => !value)}
                    aria-label={showKey ? 'Hide API key' : 'Show API key'}
                    title={showKey ? 'Hide key' : 'Show key'}
                  >
                    {showKey ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                  </button>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    className="btn btn-secondary btn-xs"
                    onClick={saveKey}
                    disabled={!keyDraft.trim() || busy}
                  >
                    {saving === 'key' ? <Spinner className="h-3 w-3" /> : <KeyRound className="h-3 w-3" />}
                    Save key
                  </button>
                  {provider.has_api_key || editingKey ? (
                    <button
                      type="button"
                      className="btn btn-ghost btn-xs"
                      onClick={() => {
                        setEditingKey(false);
                        setKeyDraft('');
                        setShowKey(false);
                      }}
                      disabled={busy}
                    >
                      Cancel
                    </button>
                  ) : null}
                </div>
                {!provider.has_api_key && provider.api_key_required ? (
                  <p className="text-[10px] leading-relaxed text-faint">
                    Or set{' '}
                    <code className="font-mono text-[10px] text-muted">{provider.env_vars[0] || 'the API key'}</code>{' '}
                    in the backend environment before starting the server.
                  </p>
                ) : null}
              </div>
            )}
          </div>

          {testResult ? (
            <div
              className={cn(
                'rounded-xl border px-2.5 py-2.5 text-[11px] leading-relaxed',
                testResult.ok
                  ? 'border-success/25 bg-success/[0.06]'
                  : 'border-danger/25 bg-danger/[0.06]',
              )}
              role="status"
            >
              <div className="flex items-center gap-1.5">
                {testResult.ok ? (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-success" />
                ) : (
                  <XCircle className="h-3.5 w-3.5 shrink-0 text-danger" />
                )}
                <span className={cn('font-medium', testResult.ok ? 'text-success' : 'text-danger')}>
                  {testResult.ok ? 'Connection verified' : 'Connection failed'}
                </span>
                {typeof testResult.latency_ms === 'number' ? (
                  <span className="ml-auto font-mono text-[10px] text-faint">{testResult.latency_ms} ms</span>
                ) : null}
              </div>
              <p className="mt-1 break-words text-[11px] text-muted">{testResult.message}</p>
              {testResult.ok && testResult.models_count ? (
                <p className="mt-0.5 text-[10px] text-faint">
                  {testResult.models_count} model{testResult.models_count === 1 ? '' : 's'} advertised by the
                  endpoint.
                </p>
              ) : null}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={testConnection}
              disabled={testing || busy || (provider.cold_start && !baseDraft.trim())}
              title="Sends a tiny test prompt using the current draft settings"
            >
              {testing ? <Spinner className="h-3.5 w-3.5" /> : <PlugZap className="h-3.5 w-3.5" />}
              Test connection
            </button>
            {dirty ? (
              <button
                type="button"
                className="btn btn-primary btn-sm ml-auto"
                onClick={saveModel}
                disabled={!modelDraft.trim() || busy}
              >
                {saving === 'model' ? <Spinner className="h-3.5 w-3.5" /> : null}
                Save changes
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
