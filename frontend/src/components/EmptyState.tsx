import { useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import {
  ArrowRight,
  Camera,
  ClipboardPaste,
  FileStack,
  PencilLine,
  ScanText,
  ShieldCheck,
  Sparkles,
  Upload,
} from 'lucide-react';
import type { Catalog } from '../types';
import { cn } from '../lib/utils';
import { useFileDrop } from '../lib/fileDrop';
import { FileQueuePanel } from './QueuePanels';
import type { QueuedFileView } from './QueuePanels';

interface EmptyStateProps {
  catalog: Catalog | null;
  onPickFile: () => void;
  onOpenCamera: () => void;
  onOpenPaste: () => void;
  onParseSample: () => void;
  sampleLoading?: boolean;
  onDropFiles?: (files: File[]) => void;
  queue?: QueuedFileView[];
  onRemoveQueuedFile?: (id: string) => void;
  onAddFiles?: () => void;
  onClearQueue?: () => void;
  onRunQueue?: () => void;
  queueStarting?: boolean;
  queueDisabledReason?: string;
}

const FORMAT_SHORT_LABELS: Record<string, string> = {
  image: 'IMG · OCR',
  po: 'PO',
  yaml: 'YAML',
  srt: 'SRT',
  vtt: 'VTT',
  json: 'JSON',
  xlsx: 'XLSX',
  csv: 'CSV',
  pptx: 'PPTX',
  docx: 'DOCX',
  odt: 'ODT',
  epub: 'EPUB',
  html: 'HTML',
  rtf: 'RTF',
  md: 'MD',
  txt: 'TXT',
  pdf: 'PDF',
};

export function EmptyState({
  catalog,
  onPickFile,
  onOpenCamera,
  onOpenPaste,
  onParseSample,
  sampleLoading,
  onDropFiles,
  queue = [],
  onRemoveQueuedFile,
  onAddFiles,
  onClearQueue,
  onRunQueue,
  queueStarting,
  queueDisabledReason,
}: EmptyStateProps) {
  const [showAllFormats, setShowAllFormats] = useState(false);
  const { active: dropActive, dropProps } = useFileDrop((files) => onDropFiles?.(files));
  const formats = useMemo(() => {
    const source = catalog?.inputFormats || [];
    return source.filter((format) => format.id !== 'paste');
  }, [catalog]);
  const visibleFormats = showAllFormats ? formats : formats.slice(0, 12);

  return (
    <div
      className={cn(
        'relative min-h-0 flex-1 overflow-y-auto transition-shadow',
        dropActive && 'ring-2 ring-inset ring-accent/40',
      )}
      data-testid="empty-state"
      {...dropProps}
    >
      <div className="pointer-events-none absolute inset-x-0 top-0 mx-auto h-[380px] max-w-4xl opacity-80">
        <div className="absolute left-1/2 top-10 h-64 w-64 -translate-x-1/2 rounded-full bg-accent/10 blur-3xl" />
        <div className="absolute left-[30%] top-24 h-40 w-40 rounded-full bg-accent/[0.06] blur-2xl" />
      </div>

      <div className="relative mx-auto flex min-h-full w-full max-w-5xl flex-col justify-center px-4 py-8 md:px-8 md:py-12">
        <div className="mx-auto w-full max-w-3xl animate-slide-up">
          {queue.length > 0 ? (
            <div className="mb-5">
              <FileQueuePanel
                files={queue}
                onRemove={(id) => onRemoveQueuedFile?.(id)}
                onAddFiles={() => (onAddFiles ? onAddFiles() : onPickFile())}
                onClear={onClearQueue}
                onRun={() => onRunQueue?.()}
                starting={queueStarting}
                disabledReason={queueDisabledReason}
              />
            </div>
          ) : null}
          <div className="mb-6 text-center">
            <span className="inline-flex items-center gap-2 rounded-full border border-accent/25 bg-accent/[0.07] px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.22em] text-accent">
              <Sparkles className="h-3 w-3" />
              Parse · Translate · Preserve
            </span>
            <h1 className="mx-auto mt-5 max-w-2xl font-display text-[38px] font-medium leading-[1.06] tracking-[-0.025em] text-ink sm:text-[48px] md:text-[56px]">
              Every document,
              <br />
              <span className="italic text-accent">in its right voice.</span>
            </h1>
            <p className="mx-auto mt-5 max-w-xl text-[14px] leading-relaxed text-muted md:text-[15px]">
              Bring a manual, a contract, a spreadsheet, or a film's subtitles. Glossaria keeps the
              headings, tables, code, and timestamps in place while the language changes.
            </p>
          </div>

          <div
            onClick={onPickFile}
            className="group relative cursor-pointer overflow-hidden rounded-2xl border border-dashed border-accent/35 bg-panel/70 px-5 py-8 text-center shadow-paper backdrop-blur-sm transition-all duration-200 hover:border-accent/60 hover:bg-panel md:px-10 md:py-10"
          >
            <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(500px_180px_at_50%_0%,rgb(var(--accent)/0.09),transparent_75%)]" />
            <div className="relative mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-accent/25 bg-accent/10 text-accent shadow-[0_0_0_6px_rgb(var(--accent)/0.04)] transition-transform duration-200 group-hover:-translate-y-0.5">
              <Upload className="h-6 w-6" strokeWidth={1.8} />
            </div>
            <p className="relative mt-4 font-display text-[24px] font-medium leading-tight tracking-[-0.01em] text-ink">
              {queue.length > 0 ? 'Drop more documents here' : 'Drop documents here'}
            </p>
            <p className="relative mt-1.5 text-[12.5px] text-muted">
              or click to choose files from your computer — mix formats freely
            </p>
            <div className="relative mt-5 flex flex-wrap items-center justify-center gap-2.5">
              <span className="btn btn-primary">
                <Upload className="h-3.5 w-3.5" />
                Choose files
              </span>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={(event) => {
                  event.stopPropagation();
                  onOpenCamera();
                }}
              >
                <Camera className="h-3.5 w-3.5" />
                Take photo
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={(event) => {
                  event.stopPropagation();
                  onOpenPaste();
                }}
              >
                <ClipboardPaste className="h-3.5 w-3.5" />
                Paste text
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={(event) => {
                  event.stopPropagation();
                  onParseSample();
                }}
                disabled={sampleLoading}
              >
                {sampleLoading ? (
                  <span className="h-3.5 w-3.5 animate-spin rounded-full border-[1.5px] border-current border-t-transparent" />
                ) : (
                  <ArrowRight className="h-3.5 w-3.5" />
                )}
                Try a sample
              </button>
            </div>
            <p className="relative mt-4 text-[11px] text-faint">
              PDF scans, images, and camera photos are read on this machine with local OCR and automatic language
              detection.
            </p>
          </div>

          <div className="mt-5 flex flex-wrap items-center justify-center gap-1.5">
            <span className="mr-1 text-[9.5px] font-semibold uppercase tracking-[0.18em] text-faint">Reads</span>
            {visibleFormats.map((format) => (
              <span key={format.id} title={format.label} className="chip font-mono text-[9.5px] tracking-[0.04em]">
                {FORMAT_SHORT_LABELS[format.id] || format.id.toUpperCase()}
              </span>
            ))}
            {formats.length > 12 ? (
              <button
                type="button"
                onClick={() => setShowAllFormats((value) => !value)}
                className="chip border-accent/25 bg-accent/[0.06] text-accent transition-colors hover:bg-accent/10"
              >
                {showAllFormats ? 'Show less' : `+${formats.length - 12} more`}
              </button>
            ) : null}
          </div>

          <div className="mt-8 grid gap-3 sm:grid-cols-3">
            <Feature icon={<FileStack className="h-4 w-4" />} title="Structure kept">
              Headings, paragraphs, lists, tables, code, and subtitle cues stay in place.
            </Feature>
            <Feature icon={<PencilLine className="h-4 w-4" />} title="Live and editable">
              Watch blocks arrive, then click any translated line to refine it yourself.
            </Feature>
            <Feature icon={<ShieldCheck className="h-4 w-4" />} title="Local by design">
              Keys, history, and glossary live on this machine. Nothing is synced to us.
            </Feature>
          </div>

          <div className="mt-6 flex flex-wrap items-center justify-center gap-x-4 gap-y-1.5 text-[10.5px] text-faint">
            <span className="inline-flex items-center gap-1.5">
              <ScanText className="h-3.5 w-3.5" />
              OCR fallback
            </span>
            <span className="hidden h-3 w-px bg-border sm:inline" />
            <span>50+ target languages</span>
            <span className="hidden h-3 w-px bg-border sm:inline" />
            <span>Term glossary</span>
            <span className="hidden h-3 w-px bg-border sm:inline" />
            <span>Ten export formats</span>
          </div>
        </div>
      </div>
    </div>
  );
}

function Feature({
  icon,
  title,
  children,
}: {
  icon: ReactNode;
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border/80 bg-panel/40 px-4 py-3.5 transition-colors hover:border-border hover:bg-panel/65">
      <div className="flex items-center gap-2 text-accent">
        {icon}
        <h2 className="text-[11px] font-semibold uppercase tracking-[0.13em] text-ink">{title}</h2>
      </div>
      <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">{children}</p>
    </div>
  );
}
