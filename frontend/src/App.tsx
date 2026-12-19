import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import {
  AlertTriangle,
  Loader2,
  RotateCcw,
  Upload,
} from 'lucide-react';
import type {
  Catalog,
  GlossaryTerm,
  HistoryItem,
  HistoryRecord,
  JobStatus,
  OutputBlock,
  ParsedDocument,
  Prefs,
  ProvidersState,
  SetupState,
  SidebarTab,
} from './types';
import { api, jobEventsUrl, PREF_DEFAULTS } from './lib/api';
import { SAMPLE_MARKDOWN } from './lib/sample';
import {
  loadGlossary,
  loadPrefs,
  readStoredTheme,
  saveGlossary,
  savePrefs,
  storeTheme,
} from './lib/storage';
import type { Theme } from './lib/storage';
import {
  fileAcceptList,
  languageName,
  makeInitialOutputBlocks,
  needsTranslation,
  resetOutputBlock,
} from './lib/utils';
import { newTranslationSession } from './lib/newTranslation';
import { Header, BrandMark } from './components/Header';
import { Sidebar } from './components/Sidebar';
import { EmptyState } from './components/EmptyState';
import { ReadingOverlay } from './components/ReadingOverlay';
import type { ReadingKind } from './components/ReadingOverlay';
import { Workspace } from './components/Workspace';
import type { JobProgress } from './components/Workspace';
import { PasteModal } from './components/PasteModal';
import { CameraCapture } from './components/CameraCapture';
import { SetupWizard } from './components/SetupWizard';
import type { SetupAction } from './components/SetupWizard';
import { useToast } from './components/Toasts';
import { ConfirmDialog } from './components/ui';

const EMPTY_PROGRESS: JobProgress = { runId: 0, chunkIndex: 0, chunkCount: 0, activeIndices: [] };
const JOB_STATUSES: JobStatus[] = ['idle', 'running', 'completed', 'partial', 'cancelled', 'error'];

interface JobEvent {
  type: string;
  seq?: number;
  run_id?: number;
  total_chunks?: number;
  chunk_index?: number;
  chunk_count?: number;
  block_index?: number;
  block_indices?: number[];
  block?: OutputBlock;
  block_updates?: Array<{ block_index?: number; block?: OutputBlock }>;
  error?: string | null;
  status?: string;
  translated_blocks?: number;
  total_translatable_blocks?: number;
}

function toJobStatus(value: unknown): JobStatus {
  return JOB_STATUSES.includes(value as JobStatus) ? (value as JobStatus) : 'idle';
}

function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return 'Something went wrong. Please try again.';
}

interface ReadingFileState {
  name: string;
  size: number;
  kind: ReadingKind;
}

function fileReadingKind(file: File): ReadingKind {
  const type = (file.type || '').toLowerCase();
  const name = (file.name || '').toLowerCase();
  if (
    type.startsWith('image/') ||
    /\.(png|jpe?g|webp|bmp|tiff?|gif)$/i.test(name)
  ) {
    return 'image';
  }
  if (type === 'application/pdf' || name.endsWith('.pdf')) return 'pdf';
  return 'document';
}

function BootScreen() {
  return (
    <div className="flex h-dvh items-center justify-center bg-canvas px-6">
      <div className="flex flex-col items-center text-center animate-fade-in">
        <div className="relative">
          <BrandMark className="h-14 w-14 rounded-2xl" />
          <span className="absolute -inset-3 -z-10 rounded-3xl bg-accent/10 blur-xl" />
        </div>
        <p className="mt-5 font-display text-[28px] font-medium tracking-[-0.015em] text-ink">Glossaria</p>
        <p className="mt-1 inline-flex items-center gap-2 text-[12px] text-muted">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" />
          Opening the local atelier…
        </p>
      </div>
    </div>
  );
}

function BootErrorScreen({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex h-dvh items-center justify-center bg-canvas px-6">
      <div className="w-full max-w-md rounded-2xl border border-border bg-panel p-6 text-center shadow-lift animate-slide-up">
        <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl border border-danger/25 bg-danger/10 text-danger">
          <AlertTriangle className="h-5 w-5" />
        </div>
        <h1 className="mt-4 font-display text-[25px] font-medium tracking-[-0.01em] text-ink">
          The backend is out of reach
        </h1>
        <p className="mt-2 text-[12.5px] leading-relaxed text-muted">{message}</p>
        <p className="mt-2 text-[11.5px] leading-relaxed text-faint">
          Start the app with <code className="font-mono text-muted">./start.sh</code> from the project root, or run the
          API on port 8000 and the Vite dev server on port 5173.
        </p>
        <button type="button" className="btn btn-primary btn-sm mt-5" onClick={onRetry}>
          <RotateCcw className="h-3.5 w-3.5" />
          Try again
        </button>
      </div>
    </div>
  );
}

export default function App() {
  const { toast } = useToast();

  const [theme, setTheme] = useState<Theme>(() => readStoredTheme());
  const [providers, setProviders] = useState<ProvidersState | null>(null);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [booting, setBooting] = useState(true);
  const [bootError, setBootError] = useState<string | null>(null);
  const [appReady, setAppReady] = useState(false);
  const [setup, setSetup] = useState<SetupState | null>(null);
  const [wizardOpen, setWizardOpen] = useState(false);

  const [glossary, setGlossary] = useState<GlossaryTerm[]>(() => loadGlossary());
  const [prefs, setPrefs] = useState<Prefs>({ ...PREF_DEFAULTS });
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>('history');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [isDesktop, setIsDesktop] = useState(
    () => typeof window !== 'undefined' && window.matchMedia('(min-width: 1024px)').matches,
  );

  const [doc, setDocState] = useState<ParsedDocument | null>(null);
  const [outputBlocks, setOutputBlocksState] = useState<OutputBlock[]>([]);
  const [jobId, setJobIdState] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<JobStatus>('idle');
  const [jobError, setJobError] = useState<string | null>(null);
  const [outputTargetLanguage, setOutputTargetLanguage] = useState<string | null>(null);
  const [progress, setProgress] = useState<JobProgress>(EMPTY_PROGRESS);
  const [docSession, setDocSession] = useState(0);
  const [starting, setStarting] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [readingFile, setReadingFile] = useState<ReadingFileState | null>(null);
  const [sampleLoading, setSampleLoading] = useState(false);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [pasteOpen, setPasteOpen] = useState(false);
  const [pasteBusy, setPasteBusy] = useState(false);
  const [dragActive, setDragActive] = useState(false);

  const [historyItems, setHistoryItems] = useState<HistoryItem[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyQuery, setHistoryQuery] = useState('');
  const [openingId, setOpeningId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<HistoryItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  const docRef = useRef<ParsedDocument | null>(null);
  const jobIdRef = useRef<string | null>(null);
  const outputBlocksRef = useRef<OutputBlock[]>([]);
  const historyQueryRef = useRef('');
  const historyRequestRef = useRef(0);
  const historyErrorShownRef = useRef(false);
  const streamRef = useRef<EventSource | null>(null);
  const streamClosedRef = useRef(true);
  const reconnectTimerRef = useRef<number | null>(null);
  const reconnectAttemptsRef = useRef(0);
  const lastSeqRef = useRef(0);
  const connectStreamRef = useRef<(id: string, after?: number) => void>(() => undefined);
  const saveQueueRef = useRef<Promise<void>>(Promise.resolve());
  const fileInputRef = useRef<HTMLInputElement>(null);
  const cameraInputRef = useRef<HTMLInputElement>(null);
  const parsingRef = useRef(false);
  const pasteBusyRef = useRef(false);
  const sampleBusyRef = useRef(false);

  /* ---------------------------------------------------------------- */
  /* stable state helpers                                              */
  /* ---------------------------------------------------------------- */
  const setBlocks = useCallback(
    (updater: OutputBlock[] | ((previous: OutputBlock[]) => OutputBlock[])) => {
      const previous = outputBlocksRef.current;
      const next = typeof updater === 'function' ? updater(previous) : updater;
      outputBlocksRef.current = next;
      setOutputBlocksState(next);
    },
    [],
  );

  const setJob = useCallback((id: string | null) => {
    jobIdRef.current = id;
    setJobIdState(id);
  }, []);

  const applyDoc = useCallback((next: ParsedDocument | null) => {
    docRef.current = next;
    setDocState(next);
  }, []);

  /* ---------------------------------------------------------------- */
  /* theme, preferences, glossary persistence                          */
  /* ---------------------------------------------------------------- */
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    storeTheme(theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#100f0e' : '#f7f3eb');
  }, [theme]);

  useEffect(() => {
    const query = window.matchMedia('(min-width: 1024px)');
    const handleChange = () => {
      setIsDesktop(query.matches);
      if (query.matches) setSidebarOpen(false);
    };
    handleChange();
    query.addEventListener('change', handleChange);
    return () => query.removeEventListener('change', handleChange);
  }, []);

  useEffect(() => {
    if (appReady) savePrefs(prefs);
  }, [prefs, appReady]);

  useEffect(() => {
    saveGlossary(glossary);
  }, [glossary]);

  useEffect(() => {
    historyQueryRef.current = historyQuery;
  }, [historyQuery]);

  /* ---------------------------------------------------------------- */
  /* boot                                                              */
  /* ---------------------------------------------------------------- */
  const boot = useCallback(async () => {
    setBooting(true);
    setBootError(null);
    setAppReady(false);
    setWizardOpen(false);
    try {
      const [providerState, nextCatalog, nextSetup] = await Promise.all([
        api.getProviders(),
        api.getCatalog(),
        api.getSetup(),
      ]);
      setProviders(providerState);
      setCatalog(nextCatalog);
      setSetup(nextSetup);
      setPrefs(loadPrefs(nextCatalog.languages));
      setWizardOpen(!nextSetup.completed);
      setAppReady(true);
    } catch (error) {
      setBootError(errorMessage(error));
    } finally {
      setBooting(false);
    }
  }, []);

  useEffect(() => {
    void boot();
  }, [boot]);

  /* ---------------------------------------------------------------- */
  /* history loading                                                   */
  /* ---------------------------------------------------------------- */
  const refreshHistory = useCallback(
    async (queryOverride?: string) => {
      const query = queryOverride ?? historyQueryRef.current;
      const requestId = ++historyRequestRef.current;
      setHistoryLoading(true);
      try {
        const response = await api.listHistory(query, 40, 0);
        if (requestId !== historyRequestRef.current) return;
        setHistoryItems(response.items);
        setHistoryTotal(response.total);
        historyErrorShownRef.current = false;
      } catch (error) {
        if (requestId === historyRequestRef.current && !historyErrorShownRef.current) {
          historyErrorShownRef.current = true;
          toast({
            kind: 'error',
            title: 'Could not load translation history',
            description: errorMessage(error),
          });
        }
      } finally {
        if (requestId === historyRequestRef.current) setHistoryLoading(false);
      }
    },
    [toast],
  );

  useEffect(() => {
    if (!appReady) return;
    const timer = window.setTimeout(
      () => {
        void refreshHistory(historyQuery);
      },
      historyQuery ? 250 : 0,
    );
    return () => window.clearTimeout(timer);
  }, [appReady, historyQuery, refreshHistory]);

  /* ---------------------------------------------------------------- */
  /* streaming                                                         */
  /* ---------------------------------------------------------------- */
  const closeStream = useCallback(() => {
    streamClosedRef.current = true;
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    const source = streamRef.current;
    streamRef.current = null;
    if (source) source.close();
  }, []);

  useEffect(() => () => closeStream(), [closeStream]);

  const syncFromHistory = useCallback(
    async (id: string) => {
      try {
        const record = await api.getHistory(id);
        if (jobIdRef.current !== id) return;
        applyDoc(record.document);
        setBlocks(record.output_blocks);
        setJobStatus(toJobStatus(record.status));
        setJobError(record.error ?? null);
        setOutputTargetLanguage(record.settings.target_language);
        setProgress((previous) => ({ ...previous, activeIndices: [] }));
      } catch {
        // If the sync itself fails the connection problem persists; the user still has a toast.
      }
    },
    [applyDoc, setBlocks],
  );

  const handleJobEvent = useCallback(
    (event: JobEvent, connectionId: string) => {
      if (jobIdRef.current !== connectionId) return;
      switch (event.type) {
        case 'job': {
          setJobStatus('running');
          setJobError(null);
          setProgress((previous) => ({
            runId: typeof event.run_id === 'number' ? event.run_id : previous.runId,
            chunkIndex: 0,
            chunkCount: typeof event.total_chunks === 'number' ? event.total_chunks : previous.chunkCount,
            activeIndices: [],
          }));
          break;
        }
        case 'chunk_start': {
          const indices = Array.isArray(event.block_indices)
            ? event.block_indices.filter((value): value is number => typeof value === 'number')
            : [];
          const indexSet = new Set(indices);
          setProgress((previous) => ({
            ...previous,
            chunkIndex:
              typeof event.chunk_index === 'number' ? event.chunk_index + 1 : previous.chunkIndex,
            chunkCount: typeof event.chunk_count === 'number' ? event.chunk_count : previous.chunkCount,
            activeIndices: indices,
          }));
          setBlocks((previous) =>
            previous.map((block, index) =>
              indexSet.has(index) && block.status !== 'done' && block.status !== 'kept'
                ? { ...block, status: 'translating', error: null }
                : block,
            ),
          );
          break;
        }
        case 'block': {
          const index = event.block_index;
          if (typeof index !== 'number' || !event.block) break;
          setBlocks((previous) => {
            if (index < 0 || index >= previous.length) return previous;
            const next = [...previous];
            next[index] = event.block as OutputBlock;
            return next;
          });
          setProgress((previous) => ({
            ...previous,
            activeIndices: previous.activeIndices.filter((item) => item !== index),
          }));
          break;
        }
        case 'block_error': {
          const indices = Array.isArray(event.block_indices)
            ? event.block_indices.filter((value): value is number => typeof value === 'number')
            : [];
          if (!indices.length) break;
          const indexSet = new Set(indices);
          setBlocks((previous) =>
            previous.map((block, index) =>
              indexSet.has(index) && block.status !== 'done' && block.status !== 'kept'
                ? { ...block, status: 'error', error: event.error || 'Translation failed.' }
                : block,
            ),
          );
          setProgress((previous) => ({
            ...previous,
            activeIndices: previous.activeIndices.filter((item) => !indexSet.has(item)),
          }));
          break;
        }
        case 'chunk_done': {
          setProgress((previous) => ({
            ...previous,
            chunkIndex:
              typeof event.chunk_index === 'number' ? event.chunk_index + 1 : previous.chunkIndex,
            activeIndices: [],
          }));
          break;
        }
        case 'chunk_error': {
          // Individual blocks were already marked by the preceding block_error event.
          break;
        }
        case 'done': {
          closeStream();
          const nextStatus = toJobStatus(event.status);
          setJobStatus(nextStatus);
          setJobError(event.error ?? null);
          if (Array.isArray(event.block_updates) && event.block_updates.length) {
            const updates = event.block_updates;
            setBlocks((previous) => {
              const next = [...previous];
              for (const update of updates) {
                const index = update.block_index;
                if (
                  typeof index === 'number' &&
                  index >= 0 &&
                  index < next.length &&
                  update.block
                ) {
                  next[index] = update.block;
                }
              }
              return next;
            });
          }
          setProgress((previous) => ({
            ...previous,
            chunkCount:
              typeof event.chunk_count === 'number' ? event.chunk_count : previous.chunkCount,
            chunkIndex:
              typeof event.chunk_count === 'number' ? event.chunk_count : previous.chunkIndex,
            activeIndices: [],
          }));
          void refreshHistory();
          if (nextStatus === 'completed') {
            const done = event.translated_blocks ?? 0;
            const total = event.total_translatable_blocks ?? done;
            toast({
              kind: 'success',
              title: 'Translation complete',
              description: `${done} of ${total} blocks translated. Click any translated block to edit it, or export when ready.`,
            });
          } else if (nextStatus === 'partial') {
            toast({
              kind: 'warning',
              title: 'Some blocks still need attention',
              description: event.error || 'Retry the unfinished blocks to complete the document.',
            });
          } else if (nextStatus === 'cancelled') {
            toast({
              kind: 'info',
              title: 'Translation cancelled',
              description: 'Finished blocks were kept. Retry unfinished blocks whenever you are ready.',
            });
          } else if (nextStatus === 'error') {
            toast({
              kind: 'error',
              title: 'Translation failed',
              description: event.error || 'Check the provider settings, then retry the unfinished blocks.',
            });
          }
          break;
        }
        default:
          break;
      }
    },
    [closeStream, refreshHistory, setBlocks, toast],
  );

  const connectStream = useCallback(
    (id: string, after = 0) => {
      // Close any previous connection without treating it as a failure.
      streamClosedRef.current = true;
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      const previous = streamRef.current;
      streamRef.current = null;
      if (previous) previous.close();

      let source: EventSource;
      try {
        source = new EventSource(jobEventsUrl(id, after));
      } catch {
        toast({
          kind: 'error',
          title: 'Live updates are unavailable',
          description: 'Your browser could not open the translation stream. Reload the page to check the result.',
        });
        return;
      }
      streamClosedRef.current = false;
      reconnectAttemptsRef.current = 0;
      lastSeqRef.current = after;
      streamRef.current = source;

      source.onopen = () => {
        reconnectAttemptsRef.current = 0;
      };
      source.onmessage = (message) => {
        if (streamRef.current !== source) return;
        let event: JobEvent;
        try {
          event = JSON.parse(message.data) as JobEvent;
        } catch {
          return;
        }
        if (typeof event.seq === 'number') {
          lastSeqRef.current = Math.max(lastSeqRef.current, event.seq);
        }
        handleJobEvent(event, id);
      };
      source.onerror = () => {
        if (streamRef.current !== source) return;
        source.close();
        streamRef.current = null;
        if (streamClosedRef.current) return;
        reconnectAttemptsRef.current += 1;
        if (reconnectAttemptsRef.current > 4) {
          streamClosedRef.current = true;
          toast({
            kind: 'error',
            title: 'Live updates were interrupted',
            description: 'Reopen this translation from History to refresh its progress.',
          });
          void syncFromHistory(id);
          return;
        }
        reconnectTimerRef.current = window.setTimeout(
          () => {
            if (!streamClosedRef.current && jobIdRef.current === id && !streamRef.current) {
              connectStreamRef.current(id, lastSeqRef.current);
            }
          },
          900 * reconnectAttemptsRef.current,
        );
      };
    },
    [handleJobEvent, syncFromHistory, toast],
  );

  useEffect(() => {
    connectStreamRef.current = connectStream;
  }, [connectStream]);

  /* ---------------------------------------------------------------- */
  /* document installation and parsing                                 */
  /* ---------------------------------------------------------------- */
  const installDocument = useCallback(
    (nextDocument: ParsedDocument) => {
      closeStream();
      setJob(null);
      applyDoc(nextDocument);
      setBlocks(makeInitialOutputBlocks(nextDocument.blocks));
      setJobStatus('idle');
      setJobError(null);
      setOutputTargetLanguage(null);
      setProgress({ ...EMPTY_PROGRESS });
      setDocSession((value) => value + 1);
      setSidebarOpen(false);
    },
    [applyDoc, closeStream, setBlocks, setJob],
  );

  const handleFile = useCallback(
    async (file: File) => {
      if (parsingRef.current) return;
      parsingRef.current = true;
      setReadingFile({
        name: file.name || 'Uploaded document',
        size: file.size,
        kind: fileReadingKind(file),
      });
      try {
        const nextDocument = await api.parseFile(file);
        installDocument(nextDocument);
        const detected = nextDocument.detected_language
          ? languageName(nextDocument.detected_language, catalog?.languages || [])
          : null;
        toast({
          kind: 'success',
          title: 'Document ready',
          description: `${nextDocument.metadata.format_label} · ${nextDocument.metadata.word_count.toLocaleString()} words${
            detected ? ` · ${detected} detected` : ''
          }${
            nextDocument.warnings.length ? ` · ${nextDocument.warnings.length} parsing note(s)` : ''
          }`,
        });
      } catch (error) {
        toast({
          kind: 'error',
          title: 'Could not parse that file',
          description: errorMessage(error),
        });
      } finally {
        parsingRef.current = false;
        setReadingFile(null);
      }
    },
    [catalog, installDocument, toast],
  );

  const handlePasteParse = useCallback(
    async (text: string, hint: 'auto' | 'txt' | 'md'): Promise<boolean> => {
      if (pasteBusyRef.current) return false;
      pasteBusyRef.current = true;
      setPasteBusy(true);
      try {
        const nextDocument = await api.parseText(text, hint);
        installDocument(nextDocument);
        setPasteOpen(false);
        const detected = nextDocument.detected_language
          ? languageName(nextDocument.detected_language, catalog?.languages || [])
          : null;
        toast({
          kind: 'success',
          title: 'Text ready',
          description: `${nextDocument.metadata.format_label} · ${nextDocument.metadata.word_count.toLocaleString()} words${
            detected ? ` · ${detected} detected` : ''
          }`,
        });
        return true;
      } catch (error) {
        toast({
          kind: 'error',
          title: 'Could not parse that text',
          description: errorMessage(error),
        });
        return false;
      } finally {
        pasteBusyRef.current = false;
        setPasteBusy(false);
      }
    },
    [catalog, installDocument, toast],
  );

  const handleSample = useCallback(async () => {
    if (sampleBusyRef.current) return;
    sampleBusyRef.current = true;
    setSampleLoading(true);
    try {
      const nextDocument = await api.parseText(SAMPLE_MARKDOWN, 'md');
      installDocument(nextDocument);
      toast({
        kind: 'success',
        title: 'Sample document loaded',
        description: 'Parse notes, tables, lists, code, and a quote are ready to translate.',
      });
    } catch (error) {
      toast({ kind: 'error', title: 'Could not load the sample', description: errorMessage(error) });
    } finally {
      sampleBusyRef.current = false;
      setSampleLoading(false);
    }
  }, [installDocument, toast]);

  const handleNewTranslation = useCallback(() => {
    const reset = newTranslationSession(jobIdRef.current, jobStatus);
    closeStream();
    setJob(reset.jobId);
    applyDoc(reset.doc);
    setBlocks(reset.outputBlocks);
    setJobStatus(reset.jobStatus);
    setJobError(reset.jobError);
    setOutputTargetLanguage(reset.outputTargetLanguage);
    setProgress(reset.progress);
    setDocSession((value) => value + 1);
    setSidebarOpen(false);
    setCameraOpen(false);
    setPasteOpen(false);
    if (reset.backgroundJobId) {
      toast({
        kind: 'info',
        title: 'Translation continues in the background',
        description: 'Reopen it from Recent translations whenever you are ready.',
      });
    }
    void refreshHistory();
  }, [applyDoc, closeStream, jobStatus, refreshHistory, setBlocks, setJob, toast]);

  const handleSetupFinished = useCallback(
    (action: SetupAction) => {
      setWizardOpen(false);
      setSidebarOpen(false);
      if (action === 'sample') void handleSample();
      else if (action === 'file') fileInputRef.current?.click();
      else if (action === 'paste') setPasteOpen(true);
    },
    [handleSample],
  );

  const handleFileInput = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      event.target.value = '';
      if (file) void handleFile(file);
    },
    [handleFile],
  );

  const handleCameraCapture = useCallback(
    (file: File) => {
      setCameraOpen(false);
      void handleFile(file);
    },
    [handleFile],
  );

  /* ---------------------------------------------------------------- */
  /* translation actions                                               */
  /* ---------------------------------------------------------------- */
  const openProviders = useCallback(() => {
    setSidebarTab('providers');
    if (!isDesktop) setSidebarOpen(true);
  }, [isDesktop]);

  const openGlossary = useCallback(() => {
    setSidebarTab('glossary');
    if (!isDesktop) setSidebarOpen(true);
  }, [isDesktop]);

  const openCamera = useCallback(() => {
    setSidebarOpen(false);
    const canUseInAppCamera =
      typeof navigator !== 'undefined' &&
      Boolean(navigator.mediaDevices?.getUserMedia) &&
      window.isSecureContext;
    if (canUseInAppCamera) {
      setCameraOpen(true);
    } else {
      // On phones over plain HTTP (or browsers without getUserMedia) fall back to
      // the standard capture input, which opens the native camera app.
      cameraInputRef.current?.click();
    }
  }, []);

  const handleCameraFallback = useCallback(() => {
    const input = cameraInputRef.current;
    setCameraOpen(false);
    // Trigger the native camera while the click still has user activation.
    input?.click();
  }, []);

  const openSetupGuide = useCallback(() => {
    setSidebarOpen(false);
    setWizardOpen(true);
  }, []);

  const openPaste = useCallback(() => setPasteOpen(true), []);

  const handleTranslate = useCallback(async () => {
    const currentDoc = docRef.current;
    if (!currentDoc || starting || jobStatus === 'running' || !catalog || !providers) return;
    const activeProvider = providers.providers.find((provider) => provider.active);
    if (!activeProvider) {
      toast({ kind: 'error', title: 'No provider is selected', description: 'Choose a provider in the sidebar first.' });
      openProviders();
      return;
    }
    if (!activeProvider.configured) {
      toast({
        kind: 'warning',
        title: activeProvider.api_key_required
          ? `Add a ${activeProvider.name} API key first`
          : `Configure ${activeProvider.name} first`,
        description: activeProvider.api_key_required
          ? 'Paste your key in Providers, then come back and press Translate.'
          : 'Enter its base URL and model in Providers, then come back and press Translate.',
      });
      openProviders();
      return;
    }
    const translatable = currentDoc.blocks.filter((block) => needsTranslation(block));
    if (!translatable.length) {
      toast({ kind: 'warning', title: 'Nothing to translate', description: 'This document has no translatable text.' });
      return;
    }
    if (prefs.sourceLanguage !== 'auto' && !catalog.languages.some((language) => language.code === prefs.sourceLanguage)) {
      toast({ kind: 'error', title: 'Unsupported source language' });
      return;
    }
    if (!catalog.languages.some((language) => language.code === prefs.targetLanguage)) {
      toast({ kind: 'error', title: 'Choose a target language first' });
      return;
    }
    setStarting(true);
    try {
      const summary = await api.createJob(currentDoc, {
        provider: activeProvider.id,
        model: activeProvider.model || undefined,
        source_language: prefs.sourceLanguage,
        target_language: prefs.targetLanguage,
        style: prefs.style,
        glossary: glossary.map((term) => ({ ...term })),
      });
      closeStream();
      setJob(summary.job_id);
      setJobStatus('running');
      setJobError(null);
      setOutputTargetLanguage(summary.target_language || prefs.targetLanguage);
      setBlocks(makeInitialOutputBlocks(currentDoc.blocks));
      setProgress({
        runId: summary.run_id || 0,
        chunkIndex: 0,
        chunkCount: summary.chunk_count || 0,
        activeIndices: [],
      });
      lastSeqRef.current = 0;
      reconnectAttemptsRef.current = 0;
      connectStream(summary.job_id, 0);
      void refreshHistory();
    } catch (error) {
      toast({
        kind: 'error',
        title: 'Could not start the translation',
        description: errorMessage(error),
      });
    } finally {
      setStarting(false);
    }
  }, [
    catalog,
    closeStream,
    connectStream,
    glossary,
    jobStatus,
    openProviders,
    prefs,
    providers,
    refreshHistory,
    setBlocks,
    setJob,
    starting,
    toast,
  ]);

  const handleCancel = useCallback(async () => {
    const id = jobIdRef.current;
    if (!id || cancelling) return;
    setCancelling(true);
    try {
      const summary = await api.cancelJob(id);
      if (summary.status !== 'running' && !streamRef.current) {
        void syncFromHistory(id);
      }
    } catch (error) {
      toast({ kind: 'error', title: 'Could not cancel the translation', description: errorMessage(error) });
    } finally {
      setCancelling(false);
    }
  }, [cancelling, syncFromHistory, toast]);

  const handleRetry = useCallback(
    async (indices?: number[]) => {
      const id = jobIdRef.current;
      const currentDoc = docRef.current;
      if (!id || !currentDoc || retrying || jobStatus === 'running') return;
      const translatableIndices = currentDoc.blocks
        .map((block, index) => (needsTranslation(block) ? index : -1))
        .filter((index) => index >= 0);
      const targetIndices =
        indices && indices.length
          ? indices.filter((index) => translatableIndices.includes(index))
          : translatableIndices.filter(
              (index) => outputBlocksRef.current[index]?.status !== 'done',
            );
      if (!targetIndices.length) {
        toast({ kind: 'info', title: 'Nothing to retry', description: 'Every block is already translated.' });
        return;
      }
      setRetrying(true);
      const targetSet = new Set(targetIndices);
      setBlocks((previous) =>
        previous.map((block, index) =>
          targetSet.has(index) && currentDoc.blocks[index]
            ? resetOutputBlock(block, currentDoc.blocks[index])
            : block,
        ),
      );
      try {
        const summary = await api.retryJob(id, indices && indices.length ? indices : undefined);
        closeStream();
        setJobStatus('running');
        setJobError(null);
        setProgress({
          runId: summary.run_id || 0,
          chunkIndex: 0,
          chunkCount: summary.chunk_count || 0,
          activeIndices: [],
        });
        lastSeqRef.current = 0;
        reconnectAttemptsRef.current = 0;
        connectStream(id, 0);
        void refreshHistory();
      } catch (error) {
        toast({ kind: 'error', title: 'Could not retry the translation', description: errorMessage(error) });
        void syncFromHistory(id);
      } finally {
        setRetrying(false);
      }
    },
    [closeStream, connectStream, jobStatus, refreshHistory, retrying, setBlocks, syncFromHistory, toast],
  );

  const handleRetryAll = useCallback(() => {
    void handleRetry();
  }, [handleRetry]);

  const handleRetryBlock = useCallback(
    (index: number) => {
      void handleRetry([index]);
    },
    [handleRetry],
  );

  /* ---------------------------------------------------------------- */
  /* inline editing                                                    */
  /* ---------------------------------------------------------------- */
  const persistBlocks = useCallback(
    (next: OutputBlock[]) => {
      const id = jobIdRef.current;
      if (!id) return;
      saveQueueRef.current = saveQueueRef.current.then(async () => {
        try {
          const saved = await api.patchHistory(id, { output_blocks: next });
          if (jobIdRef.current === id) {
            setHistoryItems((items) =>
              items.map((item) =>
                item.id === id
                  ? { ...item, title: saved.title, status: saved.status, updated_at: saved.updated_at }
                  : item,
              ),
            );
            void refreshHistory();
          }
        } catch (error) {
          if (jobIdRef.current === id) {
            toast({
              kind: 'error',
              title: 'Could not save your edit',
              description: errorMessage(error),
            });
          }
        }
      });
    },
    [refreshHistory, toast],
  );

  const handleEditText = useCallback(
    (index: number, text: string) => {
      const current = outputBlocksRef.current;
      const existing = current[index];
      if (!jobIdRef.current || !existing || existing.status !== 'done' || existing.text === text) return;
      const next = current.map((block, currentIndex) =>
        currentIndex === index ? { ...block, text } : block,
      );
      setBlocks(next);
      persistBlocks(next);
    },
    [persistBlocks, setBlocks],
  );

  const handleEditRows = useCallback(
    (index: number, rows: string[][]) => {
      const current = outputBlocksRef.current;
      const existing = current[index];
      if (!jobIdRef.current || !existing || existing.status !== 'done' || existing.type !== 'table') return;
      const next = current.map((block, currentIndex) =>
        currentIndex === index ? { ...block, rows } : block,
      );
      setBlocks(next);
      persistBlocks(next);
    },
    [persistBlocks, setBlocks],
  );

  /* ---------------------------------------------------------------- */
  /* history actions                                                   */
  /* ---------------------------------------------------------------- */
  const handleOpenHistory = useCallback(
    async (id: string) => {
      if (openingId) return;
      setOpeningId(id);
      try {
        const record: HistoryRecord = await api.getHistory(id);
        closeStream();
        setJob(record.id);
        applyDoc(record.document);
        setBlocks(record.output_blocks);
        setJobStatus(toJobStatus(record.status));
        setJobError(record.error ?? null);
        setOutputTargetLanguage(record.settings.target_language);
        setProgress({ ...EMPTY_PROGRESS });
        setDocSession((value) => value + 1);

        const available = new Set((catalog?.languages || []).map((language) => language.code));
        const target = available.has(record.settings.target_language)
          ? record.settings.target_language
          : prefs.targetLanguage;
        const source =
          record.settings.source_language === 'auto' || available.has(record.settings.source_language)
            ? record.settings.source_language
            : 'auto';
        setPrefs({
          targetLanguage: target,
          sourceLanguage: source,
          style: record.settings.style || 'natural',
        });
        setGlossary(record.settings.glossary || []);
        setSidebarOpen(false);

        if (record.status === 'running') {
          lastSeqRef.current = 0;
          reconnectAttemptsRef.current = 0;
          connectStream(record.id, 0);
        }
      } catch (error) {
        toast({
          kind: 'error',
          title: 'Could not open that translation',
          description: errorMessage(error),
        });
      } finally {
        setOpeningId(null);
      }
    },
    [applyDoc, catalog, closeStream, connectStream, openingId, prefs.targetLanguage, setBlocks, setJob, toast],
  );

  const confirmDelete = useCallback(async () => {
    const target = deleteTarget;
    if (!target || deleting) return;
    setDeleting(true);
    try {
      await api.deleteHistory(target.id);
      const wasCurrent = jobIdRef.current === target.id;
      if (wasCurrent) {
        closeStream();
        setJob(null);
        setJobStatus('idle');
        setJobError(null);
        setOutputTargetLanguage(null);
        setProgress({ ...EMPTY_PROGRESS });
        setBlocks(makeInitialOutputBlocks(docRef.current?.blocks || []));
      }
      setDeleteTarget(null);
      void refreshHistory();
      toast({ kind: 'info', title: 'Translation deleted', description: target.title });
    } catch (error) {
      toast({ kind: 'error', title: 'Could not delete the translation', description: errorMessage(error) });
    } finally {
      setDeleting(false);
    }
  }, [closeStream, deleteTarget, deleting, refreshHistory, setBlocks, setJob, toast]);

  /* ---------------------------------------------------------------- */
  /* drag and drop                                                     */
  /* ---------------------------------------------------------------- */
  useEffect(() => {
    let depth = 0;
    const hasFiles = (event: DragEvent) =>
      Array.from(event.dataTransfer?.types || []).includes('Files');
    const onDragEnter = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      depth += 1;
      setDragActive(true);
    };
    const onDragOver = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
    };
    const onDragLeave = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      depth = Math.max(0, depth - 1);
      if (depth === 0) setDragActive(false);
    };
    const onDrop = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      depth = 0;
      setDragActive(false);
      const files = event.dataTransfer?.files;
      if (!files || files.length === 0) return;
      if (files.length > 1) {
        toast({
          kind: 'info',
          title: 'One file at a time',
          description: 'Only the first dropped file was parsed.',
        });
      }
      void handleFile(files[0]);
    };
    window.addEventListener('dragenter', onDragEnter);
    window.addEventListener('dragover', onDragOver);
    window.addEventListener('dragleave', onDragLeave);
    window.addEventListener('drop', onDrop);
    return () => {
      window.removeEventListener('dragenter', onDragEnter);
      window.removeEventListener('dragover', onDragOver);
      window.removeEventListener('dragleave', onDragLeave);
      window.removeEventListener('drop', onDrop);
    };
  }, [handleFile, toast]);

  useEffect(() => {
    if (!sidebarOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSidebarOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [sidebarOpen]);

  const accept = useMemo(() => fileAcceptList(catalog?.inputFormats), [catalog]);
  const sidebarHistory = {
    items: historyItems,
    total: historyTotal,
    loading: historyLoading,
    query: historyQuery,
    onQueryChange: setHistoryQuery,
    activeId: jobId,
    openingId,
    onOpen: (id: string) => void handleOpenHistory(id),
    onRequestDelete: (item: HistoryItem) => setDeleteTarget(item),
  };
  /* ---------------------------------------------------------------- */
  /* render                                                            */
  /* ---------------------------------------------------------------- */
  if (!appReady) {
    if (bootError) return <BootErrorScreen message={bootError} onRetry={() => void boot()} />;
    return <BootScreen />;
  }
  if (!providers || !catalog || !setup) return <BootScreen />;

  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <Header
        providers={providers}
        theme={theme}
        onToggleTheme={() => setTheme((value) => (value === 'dark' ? 'light' : 'dark'))}
        onToggleSidebar={() => setSidebarOpen(true)}
        onOpenProviders={openProviders}
        onNewTranslation={handleNewTranslation}
      />

      <div className="relative flex min-h-0 flex-1">
        {isDesktop ? (
          <div className="flex min-h-0 shrink-0">
            <Sidebar
              tab={sidebarTab}
              onTabChange={setSidebarTab}
              providers={providers}
              onProvidersChange={setProviders}
              glossary={glossary}
              onGlossaryChange={setGlossary}
              history={sidebarHistory}
              languages={catalog.languages}
              onNewTranslation={handleNewTranslation}
              onOpenSetup={openSetupGuide}
            />
          </div>
        ) : null}

        <main className="relative flex min-h-0 min-w-0 flex-1 flex-col">
          {doc ? (
            <Workspace
              key={docSession}
              doc={doc}
              catalog={catalog}
              prefs={prefs}
              onPrefsChange={setPrefs}
              glossaryCount={glossary.length}
              providers={providers}
              outputBlocks={outputBlocks}
              jobId={jobId}
              jobStatus={jobStatus}
              jobError={jobError}
              outputTargetLanguage={outputTargetLanguage}
              progress={progress}
              starting={starting}
              retrying={retrying}
              cancelling={cancelling}
              onTranslate={() => void handleTranslate()}
              onCancel={() => void handleCancel()}
              onRetryAll={handleRetryAll}
              onRetryBlock={handleRetryBlock}
              onEditText={handleEditText}
              onEditRows={handleEditRows}
              onOpenProviders={openProviders}
              onOpenGlossary={openGlossary}
              onNewTranslation={handleNewTranslation}
              onPickFile={() => fileInputRef.current?.click()}
              onOpenCamera={openCamera}
              onOpenPaste={openPaste}
            />
          ) : (
            <EmptyState
              catalog={catalog}
              onPickFile={() => fileInputRef.current?.click()}
              onOpenCamera={openCamera}
              onOpenPaste={openPaste}
              onParseSample={() => void handleSample()}
              sampleLoading={sampleLoading}
            />
          )}
          {readingFile ? (
            <ReadingOverlay
              filename={readingFile.name}
              size={readingFile.size}
              kind={readingFile.kind}
            />
          ) : starting && doc ? (
            <ReadingOverlay
              filename={doc.filename || doc.title || 'Document'}
              stage="translation"
            />
          ) : null}
        </main>

        {sidebarOpen && !isDesktop ? (
          <div className="fixed inset-0 z-50 flex">
            <button
              type="button"
              className="absolute inset-0 cursor-default bg-black/60 backdrop-blur-sm"
              onClick={() => setSidebarOpen(false)}
              aria-label="Close sidebar"
              tabIndex={-1}
            />
            <div className="relative z-10 flex h-full animate-slide-in-left shadow-lift">
              {providers && catalog ? (
                <Sidebar
                  tab={sidebarTab}
                  onTabChange={setSidebarTab}
                  providers={providers}
                  onProvidersChange={setProviders}
                  glossary={glossary}
                  onGlossaryChange={setGlossary}
                  history={sidebarHistory}
                  languages={catalog.languages}
                  onNewTranslation={handleNewTranslation}
                  onOpenSetup={openSetupGuide}
                  onClose={() => setSidebarOpen(false)}
                />
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      {dragActive ? (
        <div className="pointer-events-none fixed inset-0 z-[90] flex items-center justify-center bg-canvas/75 p-6 backdrop-blur-md">
          <div className="flex flex-col items-center rounded-3xl border-2 border-dashed border-accent/60 bg-panel/90 px-10 py-12 text-center shadow-lift md:px-16">
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl border border-accent/25 bg-accent/10 text-accent">
              <Upload className="h-7 w-7" strokeWidth={1.7} />
            </div>
            <p className="mt-4 font-display text-[28px] font-medium tracking-[-0.015em] text-ink">Drop to parse</p>
            <p className="mt-1 text-[12.5px] text-muted">
              PDF, Word, Excel, EPUB, subtitles, localization files, images, and more.
            </p>
          </div>
        </div>
      ) : null}

      <input
        ref={fileInputRef}
        type="file"
        accept={accept}
        className="hidden"
        onChange={handleFileInput}
        aria-hidden="true"
        tabIndex={-1}
      />

      <input
        ref={cameraInputRef}
        type="file"
        accept="image/*"
        capture="environment"
        className="hidden"
        onChange={handleFileInput}
        aria-hidden="true"
        tabIndex={-1}
      />

      <PasteModal
        open={pasteOpen}
        onClose={() => setPasteOpen(false)}
        onParse={handlePasteParse}
        busy={pasteBusy}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete this translation?"
        description={
          deleteTarget ? (
            <>
              <span className="font-medium text-ink">“{deleteTarget.title}”</span> will be removed from local history.
              This cannot be undone. The original document is not stored anywhere else.
            </>
          ) : null
        }
        confirmLabel={deleting ? 'Deleting…' : 'Delete translation'}
        danger
        busy={deleting}
        onCancel={() => {
          if (!deleting) setDeleteTarget(null);
        }}
        onConfirm={() => void confirmDelete()}
      />

      {cameraOpen ? (
        <CameraCapture
          onCapture={handleCameraCapture}
          onClose={() => setCameraOpen(false)}
          onFallback={handleCameraFallback}
        />
      ) : null}

      {wizardOpen ? (
        <SetupWizard
          providers={providers}
          setup={setup}
          hasDocument={doc !== null}
          firstRun={!setup.completed}
          onProvidersChange={setProviders}
          onSetupChange={setSetup}
          onFinished={handleSetupFinished}
        />
      ) : null}
    </div>
  );
}
