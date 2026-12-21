import { FileText, FileUp, Image as ImageIcon, Loader2, X } from 'lucide-react';
import type { ParseProgress } from '../types';

export type ReadingKind = 'image' | 'pdf' | 'document';
export type ReadingStage = 'reading' | 'translation';

export function formatFileSize(size: number | null | undefined): string {
  if (!size || size <= 0) return '';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(size < 10 * 1024 ? 1 : 0)} KB`;
  if (size < 1024 * 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  return `${(size / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function readingCopy(
  kind: ReadingKind,
  stage: ReadingStage,
): { title: string; detail: string } {
  if (stage === 'translation') {
    return {
      title: 'Preparing translation…',
      detail: 'Contacting the provider and scheduling the document chunks.',
    };
  }
  if (kind === 'image') {
    return {
      title: 'Running OCR on image…',
      detail: 'Reading the image locally and detecting its language.',
    };
  }
  if (kind === 'pdf') {
    return {
      title: 'Reading PDF document…',
      detail: 'Extracting text, tables, page structure, and images locally.',
    };
  }
  return {
    title: 'Reading document…',
    detail: 'Extracting text and structure locally.',
  };
}

function progressMeta(
  kind: ReadingKind,
  stage: ReadingStage,
  progress: ParseProgress | null | undefined,
): { badge: string; title: string; detail: string; pageLabel: string | null } {
  const base = readingCopy(kind, stage);
  if (!progress || stage === 'translation') {
    return {
      badge: stage === 'translation' ? 'Preparing provider' : 'Local processing',
      title: base.title,
      detail: base.detail,
      pageLabel: null,
    };
  }
  let badge = 'Local processing';
  let title = base.title;
  if (progress.stage === 'uploading') {
    badge = 'Uploading';
    title = kind === 'pdf' ? 'Uploading PDF…' : 'Uploading document…';
  } else if (progress.stage === 'ocr') {
    badge = 'OCR scanning';
    title = kind === 'image' ? 'Running OCR on image…' : 'Scanning PDF pages…';
  } else if (progress.stage === 'finalizing' || progress.stage === 'done') {
    badge = 'Finalizing';
    title = 'Preparing document…';
  }

  let pageLabel: string | null = null;
  if (progress.stage === 'ocr' && progress.ocrTotal && progress.ocrTotal > 0) {
    const done = Math.max(0, Math.min(progress.ocrTotal, progress.ocrCompleted ?? 0));
    pageLabel = `OCR page ${done} of ${progress.ocrTotal}`;
  } else if (progress.totalPages && progress.totalPages > 0 && progress.currentPage != null) {
    const cur = Math.max(0, Math.min(progress.totalPages, progress.currentPage));
    pageLabel = `Page ${cur} of ${progress.totalPages}`;
  }

  return {
    badge,
    title,
    detail: progress.detail || base.detail,
    pageLabel,
  };
}

interface ReadingOverlayProps {
  filename?: string | null;
  size?: number | null;
  kind?: ReadingKind;
  stage?: ReadingStage;
  progress?: ParseProgress | null;
  onCancel?: () => void;
}

export function ReadingOverlay({
  filename,
  size,
  kind = 'document',
  stage = 'reading',
  progress = null,
  onCancel,
}: ReadingOverlayProps) {
  const { badge, title, detail, pageLabel } = progressMeta(kind, stage, progress);
  const sizeLabel = formatFileSize(size);
  const Icon =
    stage === 'translation' ? FileUp : kind === 'image' ? ImageIcon : FileText;
  const hasProgress = stage !== 'translation' && progress != null && Number.isFinite(progress.percent);
  const percent = hasProgress ? Math.max(0, Math.min(100, Math.round(progress.percent))) : null;

  return (
    <div
      className="absolute inset-0 z-40 flex items-center justify-center bg-canvas/80 p-4 backdrop-blur-md animate-fade-in"
      data-testid="reading-overlay"
    >
      <div
        role="status"
        aria-live="polite"
        aria-busy="true"
        className="w-full max-w-sm rounded-2xl border border-accent/30 bg-panel/95 p-6 text-center shadow-lift animate-slide-up"
      >
        <div className="relative mx-auto flex h-16 w-16 items-center justify-center rounded-2xl border border-accent/25 bg-accent/10 text-accent">
          <Icon className="h-7 w-7" strokeWidth={1.7} />
          <span className="absolute -inset-2 -z-10 rounded-3xl bg-accent/10 blur-xl" aria-hidden="true" />
        </div>
        <p className="mt-4 inline-flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-accent">
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
          {badge}
        </p>
        <h2 className="mt-2 font-display text-[27px] font-medium leading-tight tracking-[-0.015em] text-ink">
          {title}
        </h2>
        <p className="mt-2 text-[12.5px] leading-relaxed text-muted">{detail}</p>
        {filename || sizeLabel ? (
          <div className="mt-4 rounded-xl border border-border/80 bg-panel2/55 px-3 py-2.5 text-left">
            <p className="truncate font-mono text-[11px] leading-relaxed text-ink" title={filename || undefined}>
              {filename || 'Document'}
            </p>
            <div className="mt-0.5 flex items-center justify-between gap-2 font-mono text-[10px] text-faint">
              <span>{sizeLabel ? `${sizeLabel} received` : ''}</span>
              {pageLabel ? <span className="text-accent/90">{pageLabel}</span> : null}
            </div>
          </div>
        ) : null}
        {percent != null ? (
          <div className="mt-4">
            <div className="mb-1.5 flex items-center justify-between font-mono text-[10.5px] text-muted">
              <span>{pageLabel || badge}</span>
              <span className="font-semibold text-ink" data-testid="reading-progress-percent">
                {percent}%
              </span>
            </div>
            <div
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={percent}
              aria-label={title}
              className="h-2 overflow-hidden rounded-full bg-panel3"
            >
              <div
                className="h-full rounded-full bg-gradient-to-r from-accent/80 via-accent to-accent transition-[width] duration-300 ease-out"
                style={{ width: `${Math.max(2, percent)}%` }}
              />
            </div>
          </div>
        ) : (
          <div className="mt-4 h-2 overflow-hidden rounded-full bg-panel3" aria-hidden="true">
            <div className="h-full w-1/2 animate-[shimmer_1.4s_linear_infinite] rounded-full bg-gradient-to-r from-accent/30 via-accent to-accent/30 bg-[length:200%_100%]" />
          </div>
        )}
        {onCancel ? (
          <button
            type="button"
            onClick={onCancel}
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-[11.5px] font-medium text-muted transition-colors hover:border-border-strong hover:text-ink"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            Cancel
          </button>
        ) : null}
      </div>
    </div>
  );
}
