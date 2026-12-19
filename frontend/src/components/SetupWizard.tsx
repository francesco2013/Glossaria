import { useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import {
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ClipboardPaste,
  Database,
  Eye,
  EyeOff,
  FileText,
  HardDrive,
  KeyRound,
  Languages,
  Lock,
  PlugZap,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Upload,
  XCircle,
} from 'lucide-react';
import type { ProvidersState, SetupState, TestProviderResponse } from '../types';
import { api } from '../lib/api';
import { keyOriginSourceLabel } from '../lib/keyOrigin';
import { cn } from '../lib/utils';
import { useToast } from './Toasts';
import { BrandMark } from './Header';
import { CopyButton, Spinner } from './ui';

export type SetupAction = 'none' | 'sample' | 'file' | 'paste';

type StepId = 'welcome' | 'provider' | 'connect' | 'privacy' | 'ready';

const STEPS: Array<{ id: StepId; label: string }> = [
  { id: 'welcome', label: 'Welcome' },
  { id: 'provider', label: 'Engine' },
  { id: 'connect', label: 'Connect' },
  { id: 'privacy', label: 'Your data' },
  { id: 'ready', label: 'Ready' },
];

function nextStep(step: StepId): StepId | null {
  const index = STEPS.findIndex((item) => item.id === step);
  return STEPS[index + 1]?.id ?? null;
}

function previousStep(step: StepId): StepId | null {
  const index = STEPS.findIndex((item) => item.id === step);
  return STEPS[index - 1]?.id ?? null;
}

function errorText(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return 'Something went wrong. Please try again.';
}

const STRATA_COLD_START_HINT = 'Starting local model, this can take up to a minute...';

interface SetupWizardProps {
  providers: ProvidersState;
  setup: SetupState;
  hasDocument: boolean;
  firstRun: boolean;
  onProvidersChange: (next: ProvidersState) => void;
  onSetupChange: (next: SetupState) => void;
  onFinished: (action: SetupAction) => void;
}

function StepIntro({ kicker, title, children }: { kicker: string; title: string; children?: ReactNode }) {
  return (
    <div>
      <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-accent">{kicker}</p>
      <h2 className="mt-2 font-display text-[29px] font-medium leading-[1.12] tracking-[-0.018em] text-ink sm:text-[34px]">
        {title}
      </h2>
      {children ? <div className="mt-2.5 max-w-2xl text-[13px] leading-relaxed text-muted">{children}</div> : null}
    </div>
  );
}

function DataPathRow({
  icon,
  label,
  path,
  note,
}: {
  icon: ReactNode;
  label: string;
  path: string;
  note: string;
}) {
  return (
    <div className="rounded-xl border border-border/80 bg-panel2/40 px-3.5 py-3">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-accent/20 bg-accent/[0.07] text-accent">
          {icon}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <span className="section-label">{label}</span>
            <CopyButton
              text={path}
              label={`Copy ${label}`}
              successMessage="Path copied"
              iconClassName="h-3.5 w-3.5"
            />
          </div>
          <p className="mt-1 break-all font-mono text-[11px] leading-relaxed text-ink">{path}</p>
          <p className="mt-1 text-[10.5px] leading-relaxed text-faint">{note}</p>
        </div>
      </div>
    </div>
  );
}

export function SetupWizard({
  providers,
  setup,
  hasDocument,
  firstRun,
  onProvidersChange,
  onSetupChange,
  onFinished,
}: SetupWizardProps) {
  const { toast } = useToast();
  const [step, setStep] = useState<StepId>(() => (firstRun ? 'welcome' : 'provider'));
  const [selectedId, setSelectedId] = useState<string>(providers.active_provider);
  const selectedProvider =
    providers.providers.find((provider) => provider.id === selectedId) || providers.providers[0];

  const [modelDraft, setModelDraft] = useState(selectedProvider?.model || '');
  const [baseDraft, setBaseDraft] = useState(selectedProvider?.base_url || '');
  const [keyDraft, setKeyDraft] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [replaceKey, setReplaceKey] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestProviderResponse | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [modelsSource, setModelsSource] = useState<'suggested' | 'live' | 'fallback'>('suggested');
  const [modelsWarning, setModelsWarning] = useState<string | null>(null);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [finishing, setFinishing] = useState<SetupAction | null>(null);

  const bodyRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  const stepIndex = Math.max(0, STEPS.findIndex((item) => item.id === step));
  const busy = saving || testing || finishing !== null;

  const modelSuggestions = useMemo(() => {
    if (!selectedProvider) return [];
    const suggestions = new Set<string>();
    [...selectedProvider.default_models, selectedProvider.model, ...models, modelDraft.trim()].forEach((model) => {
      if (model) suggestions.add(model);
    });
    return Array.from(suggestions);
  }, [selectedProvider, models, modelDraft]);

  // When entering the connection step (or switching provider), show that
  // provider's saved settings. A draft API key is never kept across steps.
  useEffect(() => {
    if (step !== 'connect' || !selectedProvider) return;
    setModelDraft(selectedProvider.model);
    setBaseDraft(selectedProvider.base_url);
    setKeyDraft('');
    setShowKey(false);
    setReplaceKey(false);
    setTestResult(null);
    setModels([]);
    setModelsSource('suggested');
    setModelsWarning(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, selectedId]);

  useEffect(() => {
    bodyRef.current?.scrollTo({ top: 0 });
    panelRef.current?.focus({ preventScroll: true });
  }, [step]);

  function selectProvider(providerId: string) {
    const provider = providers.providers.find((item) => item.id === providerId);
    setSelectedId(providerId);
    if (provider) {
      setModelDraft(provider.model);
      setBaseDraft(provider.base_url);
      setKeyDraft('');
      setShowKey(false);
      setReplaceKey(false);
      setTestResult(null);
      setModels([]);
      setModelsSource('suggested');
      setModelsWarning(null);
    }
  }

  function advance() {
    const next = nextStep(step);
    if (next) setStep(next);
  }

  function back() {
    const previous = previousStep(step);
    if (previous) setStep(previous);
  }

  async function testConnection() {
    if (!selectedProvider || testing) return;
    setTesting(true);
    setTestResult(null);
    try {
      const result = await api.testProvider(selectedProvider.id, {
        ...(selectedProvider.base_url_editable ? { base_url: baseDraft.trim() } : {}),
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

  async function loadModels() {
    if (!selectedProvider || modelsLoading) return;
    setModelsLoading(true);
    setModelsWarning(null);
    try {
      const result = await api.fetchModels(selectedProvider.id, {
        ...(selectedProvider.base_url_editable ? { base_url: baseDraft.trim() } : {}),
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
          description: `${selectedProvider.name}'s model list is now available in the picker.`,
        });
      }
    } catch (error) {
      setModels(selectedProvider.default_models);
      setModelsSource('fallback');
      setModelsWarning(errorText(error));
    } finally {
      setModelsLoading(false);
    }
  }

  async function saveAndContinue() {
    if (!selectedProvider || saving) return;
    if (!modelDraft.trim()) {
      toast({ kind: 'warning', title: 'Choose a model first' });
      return;
    }
    if (selectedProvider.api_key_required && !selectedProvider.has_api_key && !keyDraft.trim()) {
      toast({
        kind: 'warning',
        title: `Enter a ${selectedProvider.name} API key first`,
        description: 'Or skip setup for now and add one later in Providers.',
      });
      return;
    }
    setSaving(true);
    try {
      let current = providers;
      const payload: { base_url?: string; model?: string; api_key?: string } = {};
      if (modelDraft.trim() !== selectedProvider.model) payload.model = modelDraft.trim();
      if (selectedProvider.base_url_editable && baseDraft.trim() !== selectedProvider.base_url) {
        payload.base_url = baseDraft.trim();
      }
      if (keyDraft.trim()) payload.api_key = keyDraft.trim();
      if (Object.keys(payload).length > 0) {
        current = await api.updateProvider(selectedProvider.id, payload);
        onProvidersChange(current);
      }
      if (current.active_provider !== selectedProvider.id) {
        current = await api.activateProvider(selectedProvider.id);
        onProvidersChange(current);
      }
      setKeyDraft('');
      setShowKey(false);
      setReplaceKey(false);
      setTestResult(null);
      setStep('privacy');
    } catch (error) {
      toast({
        kind: 'error',
        title: 'Could not save provider settings',
        description: errorText(error),
      });
    } finally {
      setSaving(false);
    }
  }

  async function finish(action: SetupAction) {
    if (finishing) return;
    setFinishing(action);
    try {
      const nextSetup = await api.completeSetup();
      onSetupChange(nextSetup);
      onFinished(action);
    } catch (error) {
      toast({
        kind: 'error',
        title: 'Could not save your setup progress',
        description: errorText(error),
      });
    } finally {
      setFinishing(null);
    }
  }

  if (!selectedProvider) return null;

  const usableKey =
    selectedProvider.has_api_key || !selectedProvider.api_key_required || Boolean(keyDraft.trim());
  const canSaveConnect = Boolean(modelDraft.trim()) && usableKey && !busy;
  const keySourceLabel = keyOriginSourceLabel(selectedProvider);
  const activeProvider =
    providers.providers.find((provider) => provider.active) || selectedProvider;

  return (
    <div className="fixed inset-0 z-[110] flex items-center justify-center bg-black/70 p-3 backdrop-blur-md sm:p-6">
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="setup-title"
        tabIndex={-1}
        className="flex max-h-[94vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-border bg-panel shadow-lift outline-none animate-slide-up"
      >
        <div className="shrink-0 border-b border-border/70 px-5 pb-4 pt-4 sm:px-7 sm:pt-5">
          <div className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2.5">
              <BrandMark className="h-9 w-9" />
              <div className="min-w-0">
                <p className="text-[9.5px] font-semibold uppercase tracking-[0.2em] text-faint">Glossaria setup</p>
                <p id="setup-title" className="truncate font-display text-[20px] font-medium leading-tight tracking-[-0.01em] text-ink">
                  {firstRun ? 'Your first-run guide' : 'Setup guide'}
                </p>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-xs shrink-0"
              onClick={() => void finish('none')}
              disabled={busy}
            >
              {firstRun ? 'Skip setup' : 'Close'}
            </button>
          </div>

          <div className="mt-4 grid grid-cols-5 gap-1.5" aria-label="Setup progress">
            {STEPS.map((item, index) => {
              const isCurrent = index === stepIndex;
              const isDone = index < stepIndex;
              return (
                <div key={item.id} aria-current={isCurrent ? 'step' : undefined}>
                  <div
                    className={cn(
                      'h-1 rounded-full transition-colors duration-200',
                      isDone ? 'bg-accent' : isCurrent ? 'bg-accent/65' : 'bg-panel3',
                    )}
                  />
                  <span
                    className={cn(
                      'mt-1.5 hidden text-[9.5px] font-medium uppercase tracking-[0.11em] sm:block',
                      isCurrent ? 'text-ink' : isDone ? 'text-muted' : 'text-faint',
                    )}
                  >
                    {item.label}
                  </span>
                </div>
              );
            })}
          </div>
          <p className="mt-2 text-[10.5px] text-faint sm:hidden">
            Step {stepIndex + 1} of {STEPS.length} · {STEPS[stepIndex].label}
          </p>
        </div>

        <div ref={bodyRef} className="min-h-0 flex-1 overflow-y-auto px-5 py-6 sm:px-7 sm:py-7">
          {step === 'welcome' ? (
            <div>
              <StepIntro kicker="First-time setup" title="Let’s get your atelier ready.">
                Glossaria only needs one thing before its first translation: a translation engine. This short guide
                sets one up, checks the connection, and shows you exactly where your data lives.
              </StepIntro>

              <div className="mt-6 grid gap-2.5 sm:grid-cols-3">
                <div className="rounded-xl border border-border/80 bg-panel2/40 p-3.5">
                  <Languages className="h-4 w-4 text-accent" />
                  <p className="mt-2.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink">1 · Choose</p>
                  <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">
                    DeepSeek, OpenRouter, xAI, Strata (local), or any OpenAI-compatible endpoint such as a local
                    Ollama server.
                  </p>
                </div>
                <div className="rounded-xl border border-border/80 bg-panel2/40 p-3.5">
                  <KeyRound className="h-4 w-4 text-accent" />
                  <p className="mt-2.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink">2 · Connect</p>
                  <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">
                    Your key is saved on this machine with owner-only permissions. This page only shows a mask
                    afterwards.
                  </p>
                </div>
                <div className="rounded-xl border border-border/80 bg-panel2/40 p-3.5">
                  <Sparkles className="h-4 w-4 text-accent" />
                  <p className="mt-2.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink">3 · Translate</p>
                  <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">
                    Keep headings, tables, code, and timestamps in place. Edit any block, then export.
                  </p>
                </div>
              </div>

              <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-accent/20 bg-accent/[0.055] px-3.5 py-3">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
                <p className="text-[11.5px] leading-relaxed text-muted">
                  No account, no cloud sync, and no telemetry. In step 4 you’ll see the exact folder where Glossaria
                  keeps its config and history.
                </p>
              </div>
            </div>
          ) : null}

          {step === 'provider' ? (
            <div>
              <StepIntro kicker="Step 2 · Translation engine" title="Where should the words come from?">
                Pick one to start with. You can switch providers or add others at any time from the Providers panel.
              </StepIntro>
              <div
                className="mt-5 grid gap-2.5 sm:grid-cols-2"
                role="radiogroup"
                aria-label="Translation provider"
              >
                {providers.providers.map((provider) => {
                  const selected = provider.id === selectedProvider.id;
                  const keyLabel = provider.has_api_key
                    ? 'key ready'
                    : provider.api_key_required
                      ? 'key required'
                      : provider.configured
                        ? 'key optional'
                        : 'setup needed';
                  return (
                    <button
                      key={provider.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      onClick={() => selectProvider(provider.id)}
                      className={cn(
                        'rounded-xl border p-3.5 text-left transition-all duration-150',
                        selected
                          ? 'border-accent/55 bg-accent/[0.07] shadow-[0_0_0_1px_rgb(var(--accent)/0.16)]'
                          : 'border-border/80 bg-panel2/40 hover:border-border hover:bg-panel2/75',
                      )}
                    >
                      <div className="flex items-start gap-2.5">
                        <span
                          className={cn(
                            'mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border transition-colors',
                            selected ? 'border-accent bg-accent text-accentink' : 'border-border bg-panel',
                          )}
                          aria-hidden="true"
                        >
                          {selected ? <Check className="h-2.5 w-2.5" strokeWidth={3} /> : null}
                        </span>
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-[13px] font-semibold text-ink">{provider.name}</span>
                            {provider.active && selected ? (
                              <span className="rounded-full border border-accent/25 bg-accent/10 px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-[0.1em] text-accent">
                                Active
                              </span>
                            ) : null}
                          </div>
                          <p className="mt-1 text-[11px] leading-relaxed text-muted">{provider.description}</p>
                        </div>
                      </div>
                      <div className="mt-3 flex items-center justify-between gap-2 border-t border-border/60 pt-2.5 font-mono text-[10px] text-faint">
                        <span className="truncate">{provider.model || provider.default_model}</span>
                        <span
                          className={cn(
                            'shrink-0',
                            provider.has_api_key
                              ? 'text-success'
                              : provider.api_key_required || !provider.configured
                                ? 'text-warning'
                                : 'text-faint',
                          )}
                        >
                          {keyLabel}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          ) : null}

          {step === 'connect' ? (
            <div>
              <StepIntro kicker="Step 3 · Connect" title={`Connect ${selectedProvider.name}`}>
                {selectedProvider.base_url_editable
                  ? 'Point Glossaria at any OpenAI-compatible endpoint. API keys are optional for local servers.'
                  : `Paste your ${selectedProvider.name} API key so Glossaria can send translation requests.`}
              </StepIntro>

              <div className="mt-5 space-y-4">
                {selectedProvider.base_url_editable ? (
                  <div>
                    <label htmlFor="setup-base-url" className="section-label mb-1.5 block">
                      Base URL
                    </label>
                    <input
                      id="setup-base-url"
                      className="input font-mono text-[11.5px]"
                      value={baseDraft}
                      onChange={(event) => {
                        setBaseDraft(event.target.value);
                        setTestResult(null);
                      }}
                      placeholder={
                        selectedProvider.cold_start
                          ? 'Enter the local Strata server URL'
                          : 'http://localhost:11434/v1'
                      }
                      spellCheck={false}
                      autoComplete="off"
                    />
                    <p className="mt-1 text-[10px] leading-relaxed text-faint">
                      OpenAI-compatible endpoint. Glossaria appends <code className="font-mono">/v1</code> when the
                      URL has no path.
                    </p>
                  </div>
                ) : (
                  <div className="flex items-start gap-2 rounded-lg border border-border/70 bg-panel2/45 px-3 py-2.5">
                    <Lock className="mt-0.5 h-3 w-3 shrink-0 text-faint" />
                    <div className="min-w-0">
                      <p className="section-label">Fixed endpoint</p>
                      <p className="mt-1 break-all font-mono text-[10.5px] leading-relaxed text-muted">
                        {selectedProvider.base_url}
                      </p>
                    </div>
                  </div>
                )}

                <div>
                  <div className="mb-1.5 flex items-center justify-between gap-2">
                    <label htmlFor="setup-model" className="section-label">
                      Model
                    </label>
                    {selectedProvider.cold_start ? (
                      <button
                        type="button"
                        className="inline-flex items-center gap-1 text-[10.5px] font-medium text-faint transition-colors hover:text-accent disabled:opacity-50"
                        onClick={() => void loadModels()}
                        disabled={modelsLoading || !baseDraft.trim()}
                        title="Load the provider's live model list"
                      >
                        {modelsLoading ? <Spinner className="h-3 w-3" /> : <RefreshCw className="h-3 w-3" />}
                        Load models
                      </button>
                    ) : null}
                  </div>
                  <input
                    id="setup-model"
                    list="setup-model-suggestions"
                    className="input font-mono text-[11.5px]"
                    value={modelDraft}
                    onChange={(event) => {
                      setModelDraft(event.target.value);
                      setTestResult(null);
                    }}
                    placeholder={selectedProvider.default_model}
                    spellCheck={false}
                    autoComplete="off"
                  />
                  <datalist id="setup-model-suggestions">
                    {modelSuggestions.map((model) => (
                      <option key={model} value={model} />
                    ))}
                  </datalist>
                  {selectedProvider.cold_start && (modelsLoading || testing) ? (
                    <p className="mt-1 flex items-center gap-1.5 text-[10px] leading-relaxed text-accent">
                      <Spinner className="h-3 w-3" />
                      {STRATA_COLD_START_HINT}
                    </p>
                  ) : null}
                  <p className="mt-1 text-[10px] leading-relaxed text-faint">
                    {modelsWarning ? (
                      <span className="text-warning">{modelsWarning}</span>
                    ) : modelsSource === 'live' ? (
                      `${models.length} live model${models.length === 1 ? '' : 's'} loaded · type any ID to override.`
                    ) : selectedProvider.cold_start ? (
                      'Choose a suggestion, type any model ID, or load the live list from the local server.'
                    ) : (
                      'Choose a suggestion or type any model ID. You can fetch the provider’s live model list later in Providers.'
                    )}
                  </p>
                </div>

                <div>
                  <div className="mb-1.5 flex items-center gap-1.5">
                    <KeyRound className="h-3 w-3 text-faint" />
                    <span className="section-label">API key</span>
                    {!selectedProvider.api_key_required ? (
                      <span className="text-[10px] text-faint">optional</span>
                    ) : null}
                  </div>

                  {selectedProvider.has_api_key && !replaceKey ? (
                    <div className="rounded-xl border border-border/80 bg-panel2/50 px-3 py-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="break-all font-mono text-[11px] leading-relaxed text-ink">
                          {selectedProvider.api_key_masked}
                        </span>
                        <span className="inline-flex items-center gap-1 rounded-full bg-success/10 px-1.5 py-0.5 text-[9px] font-medium text-success">
                          <CheckCircle2 className="h-2.5 w-2.5" />
                          saved
                        </span>
                      </div>
                      <p className="mt-1 text-[10px] text-faint">{keySourceLabel}</p>
                      <button
                        type="button"
                        className="btn btn-secondary btn-xs mt-2.5"
                        onClick={() => {
                          setReplaceKey(true);
                          setKeyDraft('');
                          setTestResult(null);
                        }}
                      >
                        Replace key
                      </button>
                    </div>
                  ) : (
                    <div className="space-y-2">
                      <div className="relative">
                        <input
                          id="setup-api-key"
                          type={showKey ? 'text' : 'password'}
                          className="input pr-10 font-mono text-[11.5px]"
                          value={keyDraft}
                          onChange={(event) => {
                            setKeyDraft(event.target.value);
                            setTestResult(null);
                          }}
                          placeholder={
                            selectedProvider.api_key_required
                              ? `Paste your ${selectedProvider.name} API key`
                              : 'Paste an API key (optional)'
                          }
                          autoComplete="new-password"
                          autoCapitalize="off"
                          spellCheck={false}
                          aria-label={`${selectedProvider.name} API key`}
                        />
                        <button
                          type="button"
                          className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-faint transition-colors hover:bg-panel2 hover:text-ink"
                          onClick={() => setShowKey((value) => !value)}
                          aria-label={showKey ? 'Hide API key' : 'Show API key'}
                        >
                          {showKey ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                        </button>
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-[10px] leading-relaxed text-faint">
                          Saved on this machine only; this page will show just a mask afterwards.
                        </p>
                        {selectedProvider.has_api_key ? (
                          <button
                            type="button"
                            className="btn btn-ghost btn-xs shrink-0"
                            onClick={() => {
                              setReplaceKey(false);
                              setKeyDraft('');
                              setShowKey(false);
                              setTestResult(null);
                            }}
                          >
                            Keep existing key
                          </button>
                        ) : null}
                      </div>
                      {!selectedProvider.has_api_key && selectedProvider.api_key_required ? (
                        <p className="text-[10px] leading-relaxed text-faint">
                          Or set{' '}
                          <code className="font-mono text-[10px] text-muted">
                            {selectedProvider.env_vars[0] || 'the API key'}
                          </code>{' '}
                          in the backend environment before starting Glossaria.
                        </p>
                      ) : null}
                    </div>
                  )}
                </div>

                {testResult ? (
                  <div
                    role="status"
                    className={cn(
                      'rounded-xl border px-3 py-3 text-[11px] leading-relaxed',
                      testResult.ok ? 'border-success/25 bg-success/[0.06]' : 'border-danger/25 bg-danger/[0.06]',
                    )}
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
                  </div>
                ) : null}
              </div>
            </div>
          ) : null}

          {step === 'privacy' ? (
            <div>
              <StepIntro kicker="Step 4 · Your data" title="Everything stays on this machine.">
                Glossaria has no account, no cloud sync, and no telemetry. Here is exactly where it keeps things on
                the computer running the app.
              </StepIntro>

              <div className="mt-5 space-y-2.5">
                <DataPathRow
                  icon={<HardDrive className="h-4 w-4" />}
                  label="Data folder"
                  path={setup.data_dir}
                  note="The home for provider settings and translation history. Change it with GLOSSARIA_DATA_DIR."
                />
                <DataPathRow
                  icon={<Lock className="h-4 w-4" />}
                  label="Provider config & keys"
                  path={setup.config_file}
                  note="Owner-only permissions (0600) and gitignored. Keys are write-only from the page and shown only as a mask."
                />
                <DataPathRow
                  icon={<Database className="h-4 w-4" />}
                  label="Translation history (SQLite)"
                  path={setup.database_file}
                  note="Saved documents, translated blocks, language settings, and searchable text. No API keys are stored here."
                />
              </div>

              <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-border/70 bg-panel2/40 px-3.5 py-3">
                <FileText className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
                <div className="text-[11.5px] leading-relaxed text-muted">
                  <p>
                    Uploaded documents are parsed in memory and are not written to the data folder by Glossaria.
                    Exported files are generated when you click Export and go straight to your browser downloads.
                  </p>
                  <p className="mt-1.5 text-[10.5px] text-faint">
                    Theme, glossary, and language choices live in this browser’s local storage. No API keys are kept
                    there. To reset Glossaria, stop it and remove the data folder above.
                  </p>
                </div>
              </div>
            </div>
          ) : null}

          {step === 'ready' ? (
            <div>
              <StepIntro kicker="Step 5 · Ready" title="You’re all set.">
                Glossaria is ready to parse, keep structure, and translate. The Providers panel is always available
                if you want to change engines or add another key.
              </StepIntro>

              <div className="mt-5 rounded-xl border border-accent/25 bg-accent/[0.055] px-4 py-3.5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="min-w-0">
                    <p className="section-label">Active engine</p>
                    <p className="mt-1 font-display text-[23px] font-medium leading-tight text-ink">
                      {activeProvider.name}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-[10.5px] text-faint">{activeProvider.model}</p>
                  </div>
                  <span
                    className={cn(
                      'inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-1 text-[10.5px] font-medium',
                      activeProvider.configured
                        ? 'border-success/25 bg-success/10 text-success'
                        : 'border-warning/25 bg-warning/10 text-warning',
                    )}
                  >
                    <span
                      className={cn('h-1.5 w-1.5 rounded-full', activeProvider.configured ? 'bg-success' : 'bg-warning')}
                      aria-hidden="true"
                    />
                    {activeProvider.configured
                      ? 'Ready to translate'
                      : activeProvider.api_key_required
                        ? 'Needs a key later'
                        : 'Needs setup later'}
                  </span>
                </div>
              </div>

              {!hasDocument ? (
                <div className="mt-5">
                  <p className="section-label">Open your first document</p>
                  <div className="mt-2 grid gap-2 sm:grid-cols-3">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => void finish('sample')}
                      disabled={busy}
                    >
                      {finishing === 'sample' ? <Spinner className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
                      Try the sample
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => void finish('file')}
                      disabled={busy}
                    >
                      {finishing === 'file' ? <Spinner className="h-3.5 w-3.5" /> : <Upload className="h-3.5 w-3.5" />}
                      Open a file
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => void finish('paste')}
                      disabled={busy}
                    >
                      {finishing === 'paste' ? (
                        <Spinner className="h-3.5 w-3.5" />
                      ) : (
                        <ClipboardPaste className="h-3.5 w-3.5" />
                      )}
                      Paste text
                    </button>
                  </div>
                  <p className="mt-2 text-[10.5px] leading-relaxed text-faint">
                    Each option finishes setup and opens it straight away. Or close this guide and start from the
                    home screen.
                  </p>
                </div>
              ) : (
                <p className="mt-4 text-[11.5px] leading-relaxed text-muted">
                  Your document is waiting behind this guide.
                </p>
              )}
            </div>
          ) : null}
        </div>

        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-border/70 bg-panel2/25 px-5 py-3.5 sm:px-7">
          {step !== 'welcome' ? (
            <button type="button" className="btn btn-ghost btn-sm" onClick={back} disabled={busy}>
              <ChevronLeft className="h-3.5 w-3.5" />
              Back
            </button>
          ) : (
            <span className="hidden text-[10.5px] text-faint sm:inline">Takes about a minute · nothing leaves this machine</span>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2">
            {step === 'welcome' ? (
              <button type="button" className="btn btn-primary btn-sm" onClick={advance}>
                Choose a translation engine
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            ) : null}

            {step === 'provider' ? (
              <button type="button" className="btn btn-primary btn-sm" onClick={advance}>
                Continue with {selectedProvider.name}
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            ) : null}

            {step === 'connect' ? (
              <>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => void testConnection()}
                  disabled={busy || (selectedProvider.cold_start && !baseDraft.trim())}
                >
                  {testing ? <Spinner className="h-3.5 w-3.5" /> : <PlugZap className="h-3.5 w-3.5" />}
                  Test connection
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => void saveAndContinue()}
                  disabled={!canSaveConnect}
                  title={
                    !usableKey
                      ? `Enter a ${selectedProvider.name} API key to continue, or skip setup for now.`
                      : undefined
                  }
                >
                  {saving ? <Spinner className="h-3.5 w-3.5" /> : null}
                  Save &amp; continue
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </>
            ) : null}

            {step === 'privacy' ? (
              <button type="button" className="btn btn-primary btn-sm" onClick={advance}>
                Continue
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            ) : null}

            {step === 'ready' ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void finish('none')}
                disabled={busy}
              >
                {finishing === 'none' ? <Spinner className="h-3.5 w-3.5" /> : <Check className="h-3.5 w-3.5" />}
                Finish setup
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
