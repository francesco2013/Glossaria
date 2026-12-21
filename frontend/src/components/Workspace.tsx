import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Ban,
  BookMarked,
  Camera,
  CheckCircle2,
  CircleSlash,
  ClipboardPaste,
  FileText,
  FilePlus2,
  KeyRound,
  Maximize2,
  Minimize2,
  Languages,
  Loader2,
  RotateCcw,
  Sparkles,
  Upload,
  XCircle,
} from 'lucide-react';
import type {
  BatchSummary,
  Block,
  Catalog,
  HistoryRecord,
  JobStatus,
  OutputBlock,
  ParsedDocument,
  Prefs,
  ProvidersState,
} from '../types';
import {
  blockWordCount,
  blocksToPlainText,
  cn,
  computeListMarkers,
  computeTranslationPercent,
  formatNumber,
  isRtlLanguage,
  languageName,
  needsTranslation,
} from '../lib/utils';
import { BlockView } from './BlockView';
import { ExportMenu } from './ExportMenu';
import { MobileWorkspaceHeader } from './MobileWorkspaceHeader';
import { BatchQueuePanel } from './QueuePanels';
import { CopyButton, FormatBadge, Select, Spinner } from './ui';

export interface JobProgress {
  runId: number;
  chunkIndex: number;
  chunkCount: number;
  activeIndices: number[];
  translatedWords?: number;
  totalTranslatableWords?: number;
  progressPercent?: number | null;
}

interface WorkspaceProps {
  doc: ParsedDocument;
  catalog: Catalog;
  prefs: Prefs;
  onPrefsChange: (next: Prefs) => void;
  glossaryCount: number;
  providers: ProvidersState | null;
  outputBlocks: OutputBlock[];
  jobId: string | null;
  jobStatus: JobStatus;
  jobError: string | null;
  outputTargetLanguage: string | null;
  progress: JobProgress;
  starting: boolean;
  retrying: boolean;
  cancelling: boolean;
  onTranslate: () => void;
  onCancel: () => void;
  onRetryAll: () => void;
  onRetryBlock: (index: number) => void;
  onEditText: (index: number, text: string) => void;
  onEditRows: (index: number, rows: string[][]) => void;
  onBeforeExport?: () => Promise<void>;
  onReadingModeChange?: (active: boolean) => void;
  onOpenProviders: () => void;
  onOpenGlossary: () => void;
  onNewTranslation: () => void;
  onPickFile: () => void;
  onOpenCamera: () => void;
  onOpenPaste: () => void;
  onDropFiles?: (files: File[]) => void;
}

export interface BatchWorkspaceProps {
  batch: BatchSummary;
  results: Record<string, HistoryRecord>;
  viewItemId: string | null;
  onSelectItem: (itemId: string | null) => void;
  onCancelBatch: () => void;
  onCancelItem: (itemId: string) => void;
  onRetryItem: (itemId: string) => void;
  onRetryFailed: () => void;
  cancelling: boolean;
  retrying: boolean;
  onNewTranslation: () => void;
  catalog: Catalog;
  providers: ProvidersState | null;
  onReadingModeChange?: (active: boolean) => void;
}

function countTargetWords(blocks: OutputBlock[]): number {
  let count = 0;
  for (const block of blocks) {
    if (block.status !== 'done' && block.status !== 'kept') continue;
    if (block.type === 'table') {
      for (const row of block.rows || []) {
        for (const cell of row) {
          const matches = cell.trim().match(/\S+/g);
          if (matches) count += matches.length;
        }
      }
    } else if (block.text) {
      const matches = block.text.trim().match(/\S+/g);
      if (matches) count += matches.length;
    }
  }
  return count;
}

function TargetPlaceholder({
  providerName,
  providerConfigured,
  language,
  onOpenProviders,
  onTranslate,
  starting,
}: {
  providerName: string;
  providerConfigured: boolean;
  language: string;
  onOpenProviders: () => void;
  onTranslate: () => void;
  starting: boolean;
}) {
  return (
    <div className="flex min-h-full items-center justify-center px-6 py-14">
      <div className="mx-auto max-w-sm text-center">
        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-accent/25 bg-accent/[0.08] text-accent shadow-[0_0_0_6px_rgb(var(--accent)/0.035)]">
          <Languages className="h-6 w-6" strokeWidth={1.7} />
        </div>
        <h2 className="mt-4 font-display text-[24px] font-medium leading-tight tracking-[-0.01em] text-ink">
          Waiting for your first translation
        </h2>
        <p className="mt-2 text-[12.5px] leading-relaxed text-muted">
          Choose your languages and press <span className="font-medium text-ink">Translate</span>. Every heading,
          table cell, and cue will keep its place — and you can edit any line afterwards.
        </p>
        <p className="mt-3 font-mono text-[10.5px] uppercase tracking-[0.14em] text-faint">
          Target · {language}
        </p>
        {providerConfigured ? (
          <button type="button" className="btn btn-primary btn-sm mt-5" onClick={onTranslate} disabled={starting}>
            {starting ? <Spinner className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
            Translate to {language}
          </button>
        ) : (
          <div className="mt-5">
            <p className="text-[11.5px] leading-relaxed text-warning">
              {providerName} needs an API key before it can translate.
            </p>
            <button type="button" className="btn btn-primary btn-sm mt-3" onClick={onOpenProviders}>
              <KeyRound className="h-3.5 w-3.5" />
              Set up {providerName}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

function SingleDocumentWorkspace({
  doc,
  catalog,
  prefs,
  onPrefsChange,
  glossaryCount,
  providers,
  outputBlocks,
  jobId,
  jobStatus,
  jobError,
  outputTargetLanguage,
  progress,
  starting,
  retrying,
  cancelling,
  onTranslate,
  onCancel,
  onRetryAll,
  onRetryBlock,
  onEditText,
  onEditRows,
  onBeforeExport,
  onReadingModeChange,
  onOpenProviders,
  onOpenGlossary,
  onNewTranslation,
  onPickFile,
  onOpenCamera,
  onOpenPaste,
  onDropFiles,
}: WorkspaceProps) {
  const [hovered, setHovered] = useState<number | null>(null);
  const [mobilePane, setMobilePane] = useState<'source' | 'target'>('source');
  const [mobileSettingsOpen, setMobileSettingsOpen] = useState(false);
  const [reading, setReading] = useState(false);
  const exitReadingRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    onReadingModeChange?.(reading);
    if (reading) exitReadingRef.current?.focus();
    return () => onReadingModeChange?.(false);
  }, [reading, onReadingModeChange]);
  useEffect(() => {
    if (!reading) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setReading(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [reading]);
  const leftRef = useRef<HTMLDivElement>(null);
  const rightRef = useRef<HTMLDivElement>(null);
  const programmaticRef = useRef<'source' | 'target' | null>(null);

  const languages = catalog.languages;
  const styles = catalog.styles;
  const activeProvider = providers?.providers.find((provider) => provider.active) || null;
  const running = jobStatus === 'running';
  const editingEnabled = Boolean(jobId) && !running;
  const canRetry = Boolean(jobId) && !running;

  const translatableIndices = useMemo(
    () => doc.blocks.map((block, index) => (needsTranslation(block) ? index : -1)).filter((index) => index >= 0),
    [doc.blocks],
  );
  const markers = useMemo(() => computeListMarkers(doc.blocks), [doc.blocks]);
  const targetMarkers = useMemo(() => computeListMarkers(outputBlocks), [outputBlocks]);
  const sourcePlain = useMemo(() => blocksToPlainText(doc.blocks), [doc.blocks]);
  const targetPlain = useMemo(() => blocksToPlainText(outputBlocks), [outputBlocks]);

  const totalTranslatable = translatableIndices.length;
  const doneCount = translatableIndices.filter((index) => outputBlocks[index]?.status === 'done').length;
  const allDone = Boolean(jobId) && totalTranslatable > 0 && doneCount === totalTranslatable;
  const docTranslatableWords = useMemo(
    () => translatableIndices.reduce((sum, index) => sum + blockWordCount(doc.blocks[index]), 0),
    [doc.blocks, translatableIndices],
  );
  const completedSourceWords = useMemo(
    () =>
      translatableIndices.reduce(
        (sum, index) =>
          outputBlocks[index]?.status === 'done' ? sum + blockWordCount(doc.blocks[index]) : sum,
        0,
      ),
    [doc.blocks, outputBlocks, translatableIndices],
  );
  const totalTranslatableWords =
    progress.totalTranslatableWords && progress.totalTranslatableWords > 0
      ? progress.totalTranslatableWords
      : docTranslatableWords;
  const translatedWords =
    jobStatus === 'completed'
      ? totalTranslatableWords
      : running
        ? Math.min(
            totalTranslatableWords,
            Math.max(completedSourceWords, progress.translatedWords ?? 0),
          )
        : Math.min(totalTranslatableWords, completedSourceWords);
  const percent = computeTranslationPercent({
    translatedWords,
    totalWords: totalTranslatableWords,
    doneBlocks: doneCount,
    totalBlocks: totalTranslatable,
    status: jobStatus,
  });
  const wordProgressLabel =
    totalTranslatableWords > 0
      ? `${formatNumber(translatedWords)} / ${formatNumber(totalTranslatableWords)} words`
      : `${doneCount} / ${totalTranslatable} blocks`;
  const targetStarted = Boolean(jobId) || jobStatus !== 'idle';
  const targetWords = useMemo(() => countTargetWords(outputBlocks), [outputBlocks]);

  const detectedSource =
    prefs.sourceLanguage === 'auto'
      ? doc.detected_language
        ? languageName(doc.detected_language, languages)
        : null
      : languageName(prefs.sourceLanguage, languages);
  const detectionConfidence =
    doc.detected_language_confidence !== null && doc.detected_language_confidence !== undefined
      ? Math.round(Math.min(1, Math.max(0, doc.detected_language_confidence)) * 100)
      : null;
  const detectionConfidenceLabel = detectionConfidence !== null ? ` (${detectionConfidence}%)` : '';
  const targetCode = outputTargetLanguage || prefs.targetLanguage;
  const targetLanguageLabel = languageName(targetCode, languages);
  const targetDir = isRtlLanguage(targetCode) ? 'rtl' : 'auto';
  const mobileSourceCode =
    prefs.sourceLanguage === 'auto' ? doc.detected_language || 'auto' : prefs.sourceLanguage;
  const mobileStyleName = styles.find((style) => style.id === prefs.style)?.name || prefs.style;
  const mobileLanguageSummary = `${mobileSourceCode.toUpperCase()}→${prefs.targetLanguage.toUpperCase()} · ${mobileStyleName}`;
  const mobileLanguageSummaryLabel = `${
    prefs.sourceLanguage === 'auto' && detectedSource ? detectedSource : languageName(mobileSourceCode, languages)
  } to ${languageName(prefs.targetLanguage, languages)}, ${mobileStyleName}`;
  const mobileMeta = `${doc.metadata.format_label} · ${formatNumber(doc.metadata.word_count)} words`;

  const previewTitle = doc.title || 'Untitled document';
  const filename = doc.filename || '';
  const sourceMetadata: string[] = [];
  if (doc.metadata.page_count !== null && doc.metadata.page_count !== undefined) {
    sourceMetadata.push(
      `${formatNumber(doc.metadata.page_count)} ${doc.metadata.page_count === 1 ? 'page' : 'pages'}${
        doc.metadata.page_count_estimated ? ' est.' : ''
      }`,
    );
  }
  sourceMetadata.push(`${formatNumber(doc.metadata.word_count)} words`);
  sourceMetadata.push(`${formatNumber(doc.metadata.char_count)} characters`);

  useEffect(() => {
    // Reveal the translated pane when a translation is opened or started.
    setMobilePane(jobId ? 'target' : 'source');
  }, [jobId]);

  const handleScroll = useCallback((side: 'source' | 'target') => {
    if (programmaticRef.current === side) {
      programmaticRef.current = null;
      return;
    }
    const left = leftRef.current;
    const right = rightRef.current;
    if (!left || !right) return;
    const from = side === 'source' ? left : right;
    const to = side === 'source' ? right : left;
    const fromMax = from.scrollHeight - from.clientHeight;
    const toMax = to.scrollHeight - to.clientHeight;
    if (fromMax <= 2 || toMax <= 2) return;
    const ratio = Math.min(1, Math.max(0, from.scrollTop / fromMax));
    const nextScroll = ratio * toMax;
    if (Math.abs(to.scrollTop - nextScroll) < 1) return;
    programmaticRef.current = side === 'source' ? 'target' : 'source';
    to.scrollTop = nextScroll;
  }, []);

  const handleHover = useCallback((index: number | null) => setHovered(index), []);

  function updatePrefs(patch: Partial<Prefs>) {
    onPrefsChange({ ...prefs, ...patch });
  }

  const translateDisabled = starting || running || totalTranslatable === 0;
  const translateTitle =
    totalTranslatable === 0
      ? 'This document has no translatable text.'
      : activeProvider && !activeProvider.configured
        ? `${activeProvider.name} needs an API key. Click Translate to set it up.`
        : `${activeProvider?.name || 'Active provider'}${activeProvider?.model ? ` · ${activeProvider.model}` : ''}`;

  const exportDisabled = running || !jobId;
  const exportDisabledReason = running
    ? 'Wait for the translation to finish before exporting.'
    : 'Start a translation before exporting.';

  const statusMeta = (() => {
    if (!jobId) return null;
    if (jobStatus === 'running') {
      const chunkText =
        progress.chunkCount > 0
          ? progress.chunkIndex > 0
            ? `Chunk ${Math.min(progress.chunkIndex, progress.chunkCount)} of ${progress.chunkCount}`
            : `${progress.chunkCount} chunk${progress.chunkCount === 1 ? '' : 's'} queued`
          : '';
      return {
        label: 'Translating',
        meta: `Block ${doneCount} of ${totalTranslatable}${chunkText ? ` · ${chunkText}` : ''}`,
        icon: <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" />,
        bar: 'bg-gradient-to-r from-accent/75 to-accent',
      };
    }
    if (jobStatus === 'completed') {
      return {
        label: 'Translation complete',
        meta: `${doneCount} of ${totalTranslatable} blocks · ${progress.chunkCount} chunk${progress.chunkCount === 1 ? '' : 's'}`,
        icon: <CheckCircle2 className="h-3.5 w-3.5 text-success" />,
        bar: 'bg-success',
      };
    }
    if (jobStatus === 'partial') {
      return {
        label: 'Partially translated',
        meta: `${doneCount} of ${totalTranslatable} blocks done · retry the unfinished blocks to continue`,
        icon: <AlertTriangle className="h-3.5 w-3.5 text-warning" />,
        bar: 'bg-warning',
      };
    }
    if (jobStatus === 'cancelled') {
      return {
        label: 'Translation cancelled',
        meta: `${doneCount} of ${totalTranslatable} blocks kept · retry unfinished blocks whenever you are ready`,
        icon: <CircleSlash className="h-3.5 w-3.5 text-faint" />,
        bar: 'bg-faint',
      };
    }
    if (jobStatus === 'error') {
      return {
        label: 'Translation failed',
        meta: `${doneCount} of ${totalTranslatable} blocks done`,
        icon: <XCircle className="h-3.5 w-3.5 text-danger" />,
        bar: 'bg-danger',
      };
    }
    return null;
  })();

  return (
    <div className={cn("flex min-h-0 flex-1 flex-col", reading && "reader-focus fixed inset-0 z-50 bg-canvas")}>
      {reading && <div className="flex shrink-0 items-center gap-2 border-b border-border px-3 py-1">
        <h1 className="min-w-0 flex-1 truncate font-display text-lg text-ink">{previewTitle}</h1>
        <button ref={exitReadingRef} type="button" className="btn btn-secondary btn-sm min-h-11" onClick={() => setReading(false)}><Minimize2 className="h-4 w-4" /> Exit reading mode</button>
      </div>}
      <MobileWorkspaceHeader
        title={previewTitle}
        meta={mobileMeta}
        languageSummary={mobileLanguageSummary}
        languageSummaryLabel={mobileLanguageSummaryLabel}
        settingsOpen={mobileSettingsOpen}
        onToggleSettings={() => setMobileSettingsOpen((value) => !value)}
        onNewTranslation={onNewTranslation}
        prefs={prefs}
        languages={languages}
        styles={styles}
        onPrefsChange={onPrefsChange}
        glossaryCount={glossaryCount}
        onOpenGlossary={() => {
          setMobileSettingsOpen(false);
          onOpenGlossary();
        }}
        jobId={jobId}
        jobStatus={jobStatus}
        starting={starting}
        cancelling={cancelling}
        retrying={retrying}
        allDone={allDone}
        translateDisabled={translateDisabled}
        translateTitle={translateTitle}
        onTranslate={() => {
          setMobileSettingsOpen(false);
          onTranslate();
        }}
        onCancel={() => {
          setMobileSettingsOpen(false);
          onCancel();
        }}
        onRetryAll={() => {
          setMobileSettingsOpen(false);
          onRetryAll();
        }}
        onDropFiles={onDropFiles}
      />

      {/* Toolbar */}
      <div className="reader-chrome relative z-30 hidden shrink-0 border-b border-border/70 bg-panel/30 px-4 pb-3.5 pt-4 backdrop-blur-sm md:block md:px-6">
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10.5px] leading-none text-faint">
              <FormatBadge format={doc.format} />
              <span>{doc.metadata.format_label}</span>
              {sourceMetadata.map((item) => (
                <span key={item} className="inline-flex items-center gap-2">
                  <span className="h-2.5 w-px bg-border" aria-hidden="true" />
                  {item}
                </span>
              ))}
              {detectedSource ? (
                <span className="inline-flex items-center gap-2">
                  <span className="h-2.5 w-px bg-border" aria-hidden="true" />
                  <span className="truncate">
                    {prefs.sourceLanguage === 'auto'
                      ? `Auto-detected · ${detectedSource}${detectionConfidenceLabel}`
                      : detectedSource}
                  </span>
                </span>
              ) : null}
              {filename ? (
                <span className="inline-flex min-w-0 items-center gap-2">
                  <span className="h-2.5 w-px bg-border" aria-hidden="true" />
                  <span className="max-w-[200px] truncate" title={filename}>
                    {filename}
                  </span>
                </span>
              ) : null}
            </div>
            <h1
              className="mt-2 truncate font-display text-[24px] font-medium leading-tight tracking-[-0.018em] text-ink md:text-[28px]"
              title={previewTitle}
            >
              {previewTitle}
            </h1>
          </div>
          <div className="flex shrink-0 items-center gap-0.5">
            <button
              type="button"
              className="icon-btn"
              onClick={onOpenCamera}
              aria-label="Take a photo"
              title="Take a photo"
            >
              <Camera className="h-[16px] w-[16px]" />
            </button>
            <button
              type="button"
              className="icon-btn"
              onClick={onPickFile}
              aria-label="Open another file"
              title="Open another file"
            >
              <Upload className="h-[16px] w-[16px]" />
            </button>
            <button
              type="button"
              className="icon-btn"
              onClick={onOpenPaste}
              aria-label="Paste new text"
              title="Paste new text"
            >
              <ClipboardPaste className="h-[16px] w-[16px]" />
            </button>
          </div>
        </div>

        <div className="mt-3.5 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onNewTranslation}
            title="Start a new translation"
            aria-label="New translation"
          >
            <FilePlus2 className="h-3.5 w-3.5" />
            New translation
          </button>
          <div className="flex min-w-0 items-center gap-1.5 rounded-xl border border-border bg-panel/70 p-1">
            <div className="flex min-w-0 items-center gap-1.5 pl-1">
              <span className="hidden pl-1 text-[9px] font-semibold uppercase tracking-[0.16em] text-faint sm:inline">
                From
              </span>
              <Select
                aria-label="Source language"
                value={prefs.sourceLanguage}
                onChange={(event) => updatePrefs({ sourceLanguage: event.target.value })}
                disabled={running}
                wrapperClassName="w-[124px] sm:w-[146px]"
                className="h-7 rounded-md border-transparent bg-transparent py-0 pl-1.5 pr-7 text-[12px]"
              >
                <option value="auto">
                  {doc.detected_language ? `Auto · ${detectedSource}` : 'Auto-detect'}
                </option>
                {languages.map((language) => (
                  <option key={language.code} value={language.code}>
                    {language.name}
                  </option>
                ))}
              </Select>
            </div>
            <ArrowRight className="h-3.5 w-3.5 shrink-0 text-faint" aria-hidden="true" />
            <div className="flex min-w-0 items-center gap-1.5">
              <span className="hidden text-[9px] font-semibold uppercase tracking-[0.16em] text-faint sm:inline">
                To
              </span>
              <Select
                aria-label="Target language"
                value={prefs.targetLanguage}
                onChange={(event) => updatePrefs({ targetLanguage: event.target.value })}
                disabled={running}
                wrapperClassName="w-[138px] sm:w-[160px]"
                className="h-7 rounded-md border-transparent bg-transparent py-0 pl-1.5 pr-7 text-[12px]"
              >
                {languages.map((language) => (
                  <option key={language.code} value={language.code}>
                    {language.name}
                  </option>
                ))}
              </Select>
            </div>
          </div>

          <Select
            aria-label="Translation style"
            title={styles.find((style) => style.id === prefs.style)?.description}
            value={prefs.style}
            onChange={(event) => updatePrefs({ style: event.target.value })}
            disabled={running}
            wrapperClassName="w-[118px]"
            className="py-2 text-[12px]"
          >
            {styles.map((style) => (
              <option key={style.id} value={style.id}>
                {style.name}
              </option>
            ))}
          </Select>

          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onOpenGlossary}
            title="Manage glossary terms"
          >
            <BookMarked className="h-3.5 w-3.5" />
            Glossary
            {glossaryCount > 0 ? (
              <span className="rounded-full bg-accent/15 px-1.5 py-0.5 font-mono text-[9px] text-accent">
                {glossaryCount}
              </span>
            ) : null}
          </button>

          <div className="ml-auto flex flex-wrap items-center gap-2">
            {running ? (
              <button type="button" className="btn btn-danger btn-sm" onClick={onCancel} disabled={cancelling}>
                {cancelling ? <Spinner className="h-3.5 w-3.5" /> : <CircleSlash className="h-3.5 w-3.5" />}
                Cancel
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={onTranslate}
                disabled={translateDisabled}
                title={translateTitle}
              >
                {starting ? <Spinner className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
                {jobId ? 'Translate again' : 'Translate'}
              </button>
            )}
            <ExportMenu
              document={doc}
              beforeExport={onBeforeExport}
              outputBlocks={outputBlocks}
              jobId={jobId}
              title={previewTitle}
              targetLanguage={outputTargetLanguage}
              formats={catalog.exportFormats}
              defaultFormatId={doc.default_export}
              disabled={exportDisabled}
              disabledReason={exportDisabledReason}
            />
            {allDone ? (
              <CopyButton
                text={targetPlain}
                iconOnly={false}
                label="Copy"
                successMessage="Translation copied to clipboard"
                className="btn btn-secondary btn-sm"
                iconClassName="h-3.5 w-3.5"
              />
            ) : null}
          </div>
        </div>
      </div>

      {/* Mobile compact progress strip */}
      {jobId && statusMeta && !reading ? (
        <div
          className="shrink-0 border-b border-border/60 bg-panel/25 px-3 py-1.5 md:hidden"
          data-testid="mobile-translation-progress"
        >
          <div className="flex items-center gap-2">
            <span className="shrink-0" aria-hidden="true">
              {statusMeta.icon}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex min-w-0 items-center justify-between gap-2">
                <span className="truncate text-[10.5px] font-medium text-ink" aria-live="polite">
                  {statusMeta.label}
                </span>
                <span className="shrink-0 font-mono text-[10px] tabular-nums text-faint">
                  <span data-testid="mobile-progress-words">{wordProgressLabel}</span>
                  <span className="mx-1 text-faint/60">·</span>
                  <span className="font-medium text-ink" data-testid="mobile-progress-percent">
                    {jobStatus === 'completed' ? '100%' : `${percent}%`}
                  </span>
                </span>
              </div>
              <div className="relative mt-1 h-1 overflow-hidden rounded-full bg-panel3">
                <div
                  className={cn('h-full rounded-full transition-[width] duration-500 ease-out', statusMeta.bar)}
                  style={{
                    width: `${
                      jobStatus === 'completed'
                        ? 100
                        : Math.max(percent, running && percent === 0 ? 5 : 0)
                    }%`,
                  }}
                />
                {running ? (
                  <div
                    className="pointer-events-none absolute inset-0 animate-[shimmer_1.5s_linear_infinite] bg-[linear-gradient(90deg,transparent,rgb(255_255_255/0.18),transparent)] bg-[length:200%_100%]"
                    aria-hidden="true"
                  />
                ) : null}
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* Progress strip */}
      {jobId && statusMeta ? (
        <div className="reader-chrome hidden shrink-0 border-b border-border/60 bg-panel/20 px-4 py-2.5 md:block md:px-6">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <div className="min-w-[200px] flex-1">
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                <span
                  className="inline-flex items-center gap-1.5 text-[11.5px] font-medium text-ink"
                  aria-live="polite"
                >
                  {statusMeta.icon}
                  {statusMeta.label}
                  {running && progress.activeIndices.length > 0 ? (
                    <span className="hidden text-[10.5px] font-normal text-faint sm:inline">
                      · writing {progress.activeIndices.length} block
                      {progress.activeIndices.length === 1 ? '' : 's'}
                    </span>
                  ) : null}
                </span>
                <span
                  className="font-mono text-[10px] tabular-nums text-faint"
                  data-testid="desktop-progress-meta"
                >
                  <span className="font-medium text-ink/90" data-testid="desktop-progress-words">
                    {wordProgressLabel}
                  </span>
                  <span className="mx-1 text-faint/60">·</span>
                  <span className="font-medium text-ink" data-testid="desktop-progress-percent">
                    {jobStatus === 'completed' ? '100%' : `${percent}%`}
                  </span>
                  <span className="mx-1.5 text-faint/60">·</span>
                  <span>{statusMeta.meta}</span>
                </span>
              </div>
              <div className="relative h-1.5 overflow-hidden rounded-full bg-panel3">
                <div
                  className={cn('h-full rounded-full transition-[width] duration-500 ease-out', statusMeta.bar)}
                  style={{
                    width: `${
                      jobStatus === 'completed'
                        ? 100
                        : Math.max(percent, running && percent === 0 ? 5 : 0)
                    }%`,
                  }}
                />
                {running ? (
                  <div
                    className="pointer-events-none absolute inset-0 animate-[shimmer_1.5s_linear_infinite] bg-[linear-gradient(90deg,transparent,rgb(255_255_255/0.18),transparent)] bg-[length:200%_100%]"
                    aria-hidden="true"
                  />
                ) : null}
              </div>
              {jobError ? (
                <p
                  className={cn(
                    'mt-1.5 line-clamp-2 text-[11px] leading-relaxed',
                    jobStatus === 'error' ? 'text-danger' : 'text-warning',
                  )}
                  title={jobError}
                >
                  {jobError}
                </p>
              ) : null}
            </div>
            {!running && !allDone ? (
              <button
                type="button"
                className="btn btn-secondary btn-xs shrink-0"
                onClick={onRetryAll}
                disabled={retrying}
              >
                {retrying ? <Spinner className="h-3 w-3" /> : <RotateCcw className="h-3 w-3" />}
                Retry unfinished
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Mobile reader tabs and slim action row */}
      <div className="reader-chrome shrink-0 border-b border-border/70 bg-panel/25 md:hidden">
        <div className="flex items-center gap-1 p-1" role="tablist" aria-label="Reader pane">
          {(['source', 'target'] as const).map((pane) => (
            <button
              key={pane}
              type="button"
              role="tab"
              aria-selected={mobilePane === pane}
              onClick={() => setMobilePane(pane)}
              className={cn(
                'min-h-11 flex-1 rounded-lg px-3 text-[12.5px] font-medium transition-colors',
                mobilePane === pane ? 'bg-panel text-ink shadow-sm' : 'text-muted hover:text-ink',
              )}
            >
              {pane === 'source' ? 'Original' : 'Translation'}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2 border-t border-border/60 px-3 py-1">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            {running ? (
              <button
                type="button"
                className="btn btn-danger btn-sm min-h-11 shrink-0"
                onClick={onCancel}
                disabled={cancelling}
              >
                {cancelling ? <Spinner className="h-3.5 w-3.5" /> : <CircleSlash className="h-3.5 w-3.5" />}
                Cancel
              </button>
            ) : jobId && !allDone ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm min-h-11 shrink-0"
                onClick={onRetryAll}
                disabled={retrying}
              >
                {retrying ? <Spinner className="h-3.5 w-3.5" /> : <RotateCcw className="h-3.5 w-3.5" />}
                Retry
              </button>
            ) : allDone ? (
              <CopyButton
                text={targetPlain}
                iconOnly={false}
                label="Copy"
                successMessage="Translation copied to clipboard"
                className="btn btn-secondary btn-sm min-h-11"
                iconClassName="h-3.5 w-3.5"
              />
            ) : (
              <button
                type="button"
                className="btn btn-primary btn-sm min-h-11 shrink-0"
                onClick={onTranslate}
                disabled={translateDisabled}
                title={translateTitle}
              >
                {starting ? <Spinner className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
                Translate
              </button>
            )}
          </div>
          {targetStarted && <button type="button" className="icon-btn min-h-11 shrink-0" aria-label="Enter reading mode" title="Enter reading mode" onClick={() => setReading(true)}><Maximize2 className="h-4 w-4" /></button>}
          <div className="shrink-0">
            <ExportMenu
              document={doc}
              beforeExport={onBeforeExport}
              outputBlocks={outputBlocks}
              jobId={jobId}
              title={previewTitle}
              targetLanguage={outputTargetLanguage}
              formats={catalog.exportFormats}
              defaultFormatId={doc.default_export}
              disabled={exportDisabled}
              disabledReason={exportDisabledReason}
            />
          </div>
        </div>
      </div>

      {/* Split pane */}
      <div className={cn("grid min-h-0 flex-1 grid-cols-1", !reading && "md:grid-cols-2")}>
        <section
          className={cn(
            'min-h-0 min-w-0 flex-col border-border/70 bg-panel/[0.16] md:flex md:border-r',
            mobilePane === 'source' ? 'flex' : 'hidden',
            reading && '!hidden',
          )}
          aria-label="Original document"
        >
          <div className="hidden h-11 shrink-0 items-center justify-between gap-2 border-b border-border/55 bg-panel/25 px-4 md:flex md:px-5">
            <div className="flex min-w-0 items-center gap-2">
              <span className="section-label">Original</span>
              <span className="truncate text-[11.5px] text-muted">
                {prefs.sourceLanguage === 'auto' && detectedSource
                  ? `Auto-detected · ${detectedSource}${detectionConfidenceLabel}`
                  : detectedSource || 'Unknown language'}
              </span>
              <span className="hidden font-mono text-[10px] text-faint sm:inline">
                {formatNumber(doc.metadata.word_count)} words
              </span>
            </div>
            <CopyButton
              text={sourcePlain}
              label="Copy original document"
              successMessage="Original copied to clipboard"
              iconClassName="h-3.5 w-3.5"
            />
          </div>
          <div
            ref={leftRef}
            onScroll={() => handleScroll('source')}
            className="pane-scroll min-h-0 flex-1 overflow-y-auto px-2 py-4 md:px-4 md:py-5"
          >
            <div className="mx-auto flex w-full max-w-[760px] flex-col gap-0.5 pb-16">
              {doc.blocks.map((block, index) => (
                <BlockView
                  key={`source-${block.id}-${index}`}
                  index={index}
                  side="source"
                  block={block}
                  marker={markers[index] || ''}
                  isHovered={hovered === index}
                  isActive={progress.activeIndices.includes(index)}
                  editable={false}
                  canRetry={false}
                  targetDir="auto"
                  onHover={handleHover}
                  onEditText={onEditText}
                  onEditRows={onEditRows}
                  onRetryBlock={onRetryBlock}
                />
              ))}
            </div>
          </div>
        </section>

        <section
          className={cn(
            'min-h-0 min-w-0 flex-col bg-panel/[0.28] md:flex',
            mobilePane === 'target' ? 'flex' : 'hidden',
            reading && '!flex',
          )}
          aria-label="Translated document"
        >
          <div className="hidden h-11 shrink-0 items-center justify-between gap-2 border-b border-border/55 bg-panel/25 px-4 md:flex md:px-5">
            <div className="flex min-w-0 items-center gap-2">
              <span className="section-label">Translation</span>
              <span className="truncate text-[11.5px] text-muted">{targetLanguageLabel}</span>
              {targetStarted ? (
                <span className="hidden font-mono text-[10px] text-faint sm:inline">
                  {formatNumber(targetWords)} words
                </span>
              ) : null}
              {editingEnabled && allDone ? (
                <span className="hidden text-[10px] text-faint xl:inline">· click any block to edit</span>
              ) : null}
            </div>
            <div className="flex items-center gap-1">
            {targetStarted && !reading && <button type="button" className="icon-btn" aria-label="Enter reading mode" title="Enter reading mode" onClick={() => setReading(true)}><Maximize2 className="h-4 w-4" /></button>}
            {allDone ? (
              <CopyButton
                text={targetPlain}
                label="Copy translation"
                successMessage="Translation copied to clipboard"
                iconClassName="h-3.5 w-3.5"
              />
            ) : null}
            </div>
          </div>
          <div
            ref={rightRef}
            onScroll={() => handleScroll('target')}
            className="pane-scroll min-h-0 flex-1 overflow-y-auto px-2 py-4 md:px-4 md:py-5"
          >
            {!targetStarted ? (
              <TargetPlaceholder
                providerName={activeProvider?.name || 'The provider'}
                providerConfigured={Boolean(activeProvider?.configured)}
                language={targetLanguageLabel}
                onOpenProviders={onOpenProviders}
                onTranslate={onTranslate}
                starting={starting}
              />
            ) : (
              <div className="mx-auto flex w-full max-w-[760px] flex-col gap-0.5 pb-16">
                {doc.blocks.map((sourceBlock, index) => {
                  const outputBlock = outputBlocks[index];
                  if (!outputBlock) return null;
                  return (
                    <BlockView
                      key={`target-${sourceBlock.id}-${index}`}
                      index={index}
                      side="target"
                      block={outputBlock}
                      marker={targetMarkers[index] || ''}
                      isHovered={hovered === index}
                      isActive={progress.activeIndices.includes(index)}
                      editable={editingEnabled && !reading}
                      canRetry={canRetry}
                      targetDir={targetDir}
                      onHover={handleHover}
                      onEditText={onEditText}
                      onEditRows={onEditRows}
                      onRetryBlock={onRetryBlock}
                    />
                  );
                })}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

export type WorkspaceComponentProps = WorkspaceProps | BatchWorkspaceProps;

export function Workspace(props: WorkspaceComponentProps) {
  if ('batch' in props && props.batch) {
    return <BatchWorkspace {...props} />;
  }
  return <SingleDocumentWorkspace {...(props as WorkspaceProps)} />;
}

const batchNoop = () => undefined;

function BatchWaiting({
  item,
  running,
}: {
  item: BatchSummary['documents'][number] | null;
  running: boolean;
}) {
  const waiting = item ? item.state === 'queued' || item.state === 'parsing' || item.state === 'translating' : running;
  return (
    <div className="flex min-h-[220px] items-center justify-center px-4 py-10" data-testid="batch-waiting">
      <div className="mx-auto max-w-sm text-center">
        {waiting ? (
          <Loader2 className="mx-auto h-6 w-6 animate-spin text-accent" />
        ) : item?.state === 'failed' ? (
          <AlertTriangle className="mx-auto h-6 w-6 text-danger" />
        ) : (
          <FileText className="mx-auto h-6 w-6 text-faint" />
        )}
        <p className="mt-3 text-[12.5px] font-medium text-ink">
          {item
            ? item.state === 'failed'
              ? 'This document could not be completed'
              : waiting
                ? 'Waiting for this document to finish…'
                : 'No translated result is available for this document'
            : running
              ? 'Completed documents will appear here as the queue progresses…'
              : 'No completed documents yet'}
        </p>
        {item?.error ? (
          <p className="mt-1.5 break-words text-[11.5px] leading-relaxed text-muted">{item.error}</p>
        ) : (
          <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">
            {waiting
              ? 'You can keep working with finished documents while the rest of the queue continues.'
              : 'Retry failed documents from the queue above to try again.'}
          </p>
        )}
      </div>
    </div>
  );
}

function BatchWorkspace({
  batch,
  results,
  viewItemId,
  onSelectItem,
  onCancelBatch,
  onCancelItem,
  onRetryItem,
  onRetryFailed,
  cancelling,
  retrying,
  onNewTranslation,
  catalog,
  providers,
  onReadingModeChange,
}: BatchWorkspaceProps) {
  const languages = catalog.languages;
  const running = batch.status === 'running';
  const targetCode = batch.target_language;
  const targetLanguageLabel = languageName(targetCode, languages);
  const targetDir = isRtlLanguage(targetCode) ? 'rtl' : 'auto';
  const [focused, setFocused] = useState(false);
  useEffect(() => {
    onReadingModeChange?.(focused);
    return () => onReadingModeChange?.(false);
  }, [focused, onReadingModeChange]);
  const [mobileOriginal, setMobileOriginal] = useState(false);
  const readerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    readerRef.current?.scrollTo({ top: 0 });
    setMobileOriginal(false);
  }, [viewItemId]);
  useEffect(() => {
    if (!focused) return;
    const exit = (event: KeyboardEvent) => { if (event.key === 'Escape') setFocused(false); };
    window.addEventListener('keydown', exit);
    return () => window.removeEventListener('keydown', exit);
  }, [focused]);
  const selectedItem = viewItemId
    ? batch.documents.find((item) => item.item_id === viewItemId) || null
    : null;
  const selectedResult = selectedItem ? results[selectedItem.item_id] : undefined;
  const selectedMarkers = useMemo(() => computeListMarkers(selectedResult?.output_blocks || []), [selectedResult]);
  const sourceMarkers = useMemo(() => computeListMarkers(selectedResult?.document.blocks || []), [selectedResult]);
  const combinedItems = batch.documents.filter(
    (item) =>
      results[item.item_id] &&
      (item.state === 'completed' ||
        ((item.state === 'failed' || item.state === 'cancelled') &&
          results[item.item_id].output_blocks.some((block) => block.status === 'done'))),
  );
  const firstResultItem = batch.documents.find((item) => results[item.item_id]) || null;
  const firstResult = firstResultItem ? results[firstResultItem.item_id] : null;
  const combinedPlain = combinedItems
    .map((item) => {
      const record = results[item.item_id];
      const heading = record.title || item.title || item.filename || `Document ${item.position}`;
      return `${heading}\n\n${blocksToPlainText(record.output_blocks)}`;
    })
    .join('\n\n');
  const exportDocuments = batch.documents
    .filter(
      (item) =>
        Boolean(item.history_id) &&
        (item.state === 'completed' || item.state === 'failed' || item.state === 'cancelled'),
    )
    .map((item) => ({
      itemId: item.item_id,
      jobId: item.history_id || null,
      title: item.title || item.filename || `Document ${item.position}`,
      state: item.state,
    }));
  const showSingle = Boolean(selectedItem);
  const exportDisabled = running || !firstResult;
  const exportDisabledReason = running
    ? 'Wait for the queue to finish before exporting.'
    : 'No completed documents to export yet.';


  return (
    <div className={cn("flex min-h-0 min-w-0 flex-1 flex-col", focused && "reader-focus fixed inset-0 z-50 bg-canvas")} data-testid="batch-workspace">
      {!focused && <div className="shrink-0 border-b border-border/70 bg-panel/35 px-3 py-1.5 md:px-5">
        <div className="flex min-w-0 items-center gap-2">
          <div className="min-w-0 flex-1">
            <h1 className="truncate font-display text-[17px] font-medium text-ink md:text-xl" title={batch.title}>{batch.title}</h1>
            <p className="truncate text-[11px] text-muted" title={`${batch.provider} · ${batch.model || ''}`}>
              {batch.total_documents} documents · {targetLanguageLabel} · {providers?.providers.find((provider) => provider.id === batch.provider)?.name || batch.provider}{batch.model ? ` · ${batch.model}` : ''}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <button type="button" className="btn btn-secondary btn-sm min-h-10" onClick={onNewTranslation} aria-label="New translation">
              <FilePlus2 className="h-3.5 w-3.5" />
              New
            </button>
            <ExportMenu
              document={selectedResult?.document || firstResult?.document || null}
              outputBlocks={selectedResult?.output_blocks || firstResult?.output_blocks || []}
              jobId={selectedItem?.history_id || firstResultItem?.history_id || null}
              title={selectedResult?.title || selectedItem?.title || batch.title}
              targetLanguage={batch.target_language}
              formats={catalog.exportFormats}
              defaultFormatId={
                showSingle && selectedResult
                  ? selectedResult.document.default_export || 'md'
                  : 'md'
              }
              disabled={exportDisabled}
              disabledReason={exportDisabledReason}
              batch={{
                id: batch.batch_id,
                title: batch.title,
                targetLanguage: batch.target_language,
                documents: exportDocuments,
              }}
              defaultScope={showSingle ? 'document' : 'batch'}
              selectedItemId={showSingle ? selectedItem?.item_id || null : null}
            />
          </div>
        </div>
      </div>}

      {!focused && <BatchQueuePanel
        batch={batch}
        viewItemId={viewItemId}
        onSelectItem={onSelectItem}
        onCancelBatch={onCancelBatch}
        onCancelItem={onCancelItem}
        onRetryItem={onRetryItem}
        onRetryFailed={onRetryFailed}
        cancelling={cancelling}
        retrying={retrying}
      />}

      <div className="flex min-w-0 shrink-0 items-center gap-2 border-b border-border/60 px-3 py-1 md:px-5">
        <Select aria-label="Document view" value={viewItemId || ''} onChange={(event) => onSelectItem(event.target.value || null)}
          wrapperClassName="min-w-0 flex-1" className="h-10 w-full truncate text-sm">
          <option value="">All documents</option>
          {batch.documents.map((item) => (
            <option key={item.item_id} value={item.item_id}>{item.position}. {item.title || item.filename || 'Document'}</option>
          ))}
        </Select>
        {showSingle && selectedResult && !focused && <button type="button" className="btn btn-secondary btn-sm min-h-10 md:hidden" onClick={() => setMobileOriginal(!mobileOriginal)}>{mobileOriginal ? 'Translation' : 'Original'}</button>}
        {!showSingle && combinedItems.length > 0 && <CopyButton text={combinedPlain} label="Copy all" successMessage="All translated documents copied" />}
        <button type="button" className="icon-btn min-h-10 shrink-0" onClick={() => {setFocused(!focused); setMobileOriginal(false);}} aria-label={focused ? 'Exit reading mode' : 'Enter reading mode'} title={focused ? 'Exit reading mode' : 'Enter reading mode'}>
          {focused ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
        </button>
      </div>

      <div ref={readerRef}
        className="pane-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-3 md:px-6 md:py-5"
        data-testid="batch-result-pane" tabIndex={0} role="region" aria-label="Translated results"
      >
        {showSingle ? (
          selectedResult && selectedItem ? (
            <div
              className="mx-auto flex w-full max-w-[1120px] flex-col gap-3"
              data-testid="batch-single-document"
              data-document-id={selectedItem.item_id}
            >
              <div className="px-2 py-1">
                <p className="section-label">Document {selectedItem.position}</p>
                <h2 className="mt-1 break-words font-display text-[20px] font-medium leading-tight tracking-[-0.01em] text-ink md:text-[22px]">
                  {selectedResult.title || selectedItem.title || selectedItem.filename}
                </h2>
                <p className="mt-1 text-[11px] text-faint">
                  {selectedResult.document.metadata.format_label} ·{' '}
                  {formatNumber(selectedResult.document.metadata.word_count)} words ·{' '}
                  {targetLanguageLabel}
                  {selectedItem.filename ? ` · ${selectedItem.filename}` : ''}{selectedItem.state === 'failed' ? ' · Partially translated' : selectedItem.state === 'cancelled' ? ' · Cancelled' : ''}
                </p>
              </div>
              <div className={cn("grid gap-4", !focused && "md:grid-cols-2")}>
                <section
                  className={cn("min-w-0 rounded-xl border border-border/70 bg-panel/[0.16]", focused ? "hidden" : mobileOriginal ? "block" : "hidden md:block")}
                  aria-label="Original document"
                >
                  <div className="flex h-11 items-center gap-2 border-b border-border/55 bg-panel/25 px-4">
                    <span className="section-label">Original</span>
                    <span className="truncate text-[11px] text-muted">
                      {selectedResult.document.metadata.format_label}
                    </span>
                  </div>
                  <div className="flex flex-col gap-0.5 px-1 py-3 md:px-2">
                    {selectedResult.document.blocks.map((block, index) => (
                      <BlockView
                        key={`batch-source-${selectedItem.item_id}-${block.id}-${index}`}
                        index={index}
                        side="source"
                        block={block}
                        marker={sourceMarkers[index] || ''}
                        isHovered={false}
                        isActive={false}
                        editable={false}
                        canRetry={false}
                        targetDir="auto"
                        onHover={batchNoop}
                        onEditText={batchNoop}
                        onEditRows={batchNoop}
                        onRetryBlock={batchNoop}
                      />
                    ))}
                  </div>
                </section>
                <section
                  className={cn("min-w-0 rounded-xl border border-border/70 bg-panel/[0.28]", mobileOriginal && !focused && "hidden md:block")}
                  aria-label="Translated document"
                >
                  <div className="flex h-11 items-center justify-between gap-2 border-b border-border/55 bg-panel/25 px-4">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="section-label">Translation</span>
                      <span className="truncate text-[11px] text-muted">{targetLanguageLabel}</span>
                    </div>
                    <CopyButton
                      text={blocksToPlainText(selectedResult.output_blocks)}
                      label="Copy document"
                      successMessage="Translation copied to clipboard"
                      iconClassName="h-3.5 w-3.5"
                    />
                  </div>
                  <div
                    className="flex flex-col gap-0.5 px-1 py-3 md:px-2"
                    dir={targetDir === 'auto' ? undefined : targetDir}
                  >
                    {(selectedItem.state === 'failed' || selectedItem.state === 'cancelled') &&
                      !selectedResult.output_blocks.some((block) => block.status === 'done') ? (
                        <BatchWaiting item={selectedItem} running={running} />
                    ) : selectedResult.output_blocks.map((block, index) => (
                      <BlockView
                        key={`batch-target-${selectedItem.item_id}-${block.id}-${index}`}
                        index={index}
                        side="target"
                        block={block}
                        marker={selectedMarkers[index] || ''}
                        isHovered={false}
                        isActive={false}
                        editable={false}
                        canRetry={false}
                        targetDir={targetDir}
                        onHover={batchNoop}
                        onEditText={batchNoop}
                        onEditRows={batchNoop}
                        onRetryBlock={batchNoop}
                      />
                    ))}
                  </div>
                </section>
              </div>
            </div>
          ) : (
            <BatchWaiting item={selectedItem} running={running} />
          )
        ) : combinedItems.length === 0 ? (
          <BatchWaiting item={null} running={running} />
        ) : (
          <div
            className="mx-auto flex w-full max-w-[860px] flex-col gap-7"
            data-testid="batch-combined-result"
          >
            {combinedItems.map((item) => {
              const record = results[item.item_id];
              const targetMarkers = computeListMarkers(record.output_blocks);
              const heading =
                record.title || item.title || item.filename || `Document ${item.position}`;
              return (
                <section
                  key={item.item_id}
                  id={`batch-doc-${item.item_id}`}
                  className="scroll-mt-4"
                  data-testid="batch-document-section"
                  data-document-id={item.item_id}
                >
                  <header className="mb-2 flex items-start justify-between gap-2 border-b border-border/70 pb-2">
                    <div className="min-w-0">
                      <p className="section-label">
                        Document {item.position} of {batch.total_documents}
                      </p>
                      <h2 className="mt-1 break-words font-display text-[20px] font-medium leading-tight tracking-[-0.01em] text-ink md:text-[22px]">
                        {heading}
                      </h2>
                      <p className="mt-1 text-[10.5px] text-faint">
                        {record.document.metadata.format_label} ·{' '}
                        {formatNumber(record.document.metadata.word_count)} words
                        {item.state === 'failed' ? ' · Partially translated' : item.state === 'cancelled' ? ' · Cancelled' : ''}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        className="btn btn-secondary btn-xs"
                        onClick={() => onSelectItem(item.item_id)}
                      >
                        Inspect
                      </button>
                      <CopyButton
                        text={blocksToPlainText(record.output_blocks)}
                        label="Copy document"
                        successMessage="Document copied to clipboard"
                        className="btn btn-secondary btn-xs"
                        iconClassName="h-3 w-3"
                      />
                    </div>
                  </header>
                  <div
                    className="flex flex-col gap-0.5"
                    dir={targetDir === 'auto' ? undefined : targetDir}
                  >
                    {record.output_blocks.map((block, index) => (
                      <BlockView
                        key={`batch-combined-${item.item_id}-${block.id}-${index}`}
                        index={index}
                        side="target"
                        block={block}
                        marker={targetMarkers[index] || ''}
                        isHovered={false}
                        isActive={false}
                        editable={false}
                        canRetry={false}
                        targetDir={targetDir}
                        onHover={batchNoop}
                        onEditText={batchNoop}
                        onEditRows={batchNoop}
                        onRetryBlock={batchNoop}
                      />
                    ))}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
