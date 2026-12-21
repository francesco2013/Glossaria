import { useEffect, useRef } from 'react';
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  ChevronDown,
  CircleSlash,
  FileText,
  Image as ImageIcon,
  Loader2,
  Plus,
  RotateCcw,
  Sparkles,
  X,
} from 'lucide-react';
import type { BatchItemSummary, BatchSummary, DocumentState } from '../types';
import { formatFileSize } from './ReadingOverlay';
import { Spinner } from './ui';
import { cn, formatNumber } from '../lib/utils';

export interface QueuedFileView {
  id: string;
  name: string;
  size: number;
  format: string;
}

interface FileQueuePanelProps {
  files: QueuedFileView[];
  onRemove: (id: string) => void;
  onAddFiles: () => void;
  onClear?: () => void;
  onRun: () => void;
  starting?: boolean;
  disabledReason?: string;
}

function FileKindIcon({ format }: { format: string }) {
  const lower = format.toLowerCase();
  if (lower === 'image') return <ImageIcon className="h-4 w-4" />;
  return <FileText className="h-4 w-4" />;
}

export function FileQueuePanel({
  files,
  onRemove,
  onAddFiles,
  onClear,
  onRun,
  starting,
  disabledReason,
}: FileQueuePanelProps) {
  if (!files.length) return null;
  return (
    <section
      className="rounded-2xl border border-border/80 bg-panel/65 p-4 shadow-paper backdrop-blur-sm md:p-5"
      data-testid="file-queue"
      aria-label="Selected documents"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="section-label">Ready to translate</p>
          <h2 className="mt-1 font-display text-[20px] font-medium leading-tight tracking-[-0.01em] text-ink">
            {files.length} document{files.length === 1 ? '' : 's'} queued
          </h2>
          <p className="mt-1 text-[11.5px] leading-relaxed text-muted">
            Add more files or remove any item. Documents are translated one at a time, in order,
            and each completed document is saved to history.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="btn btn-secondary btn-sm" onClick={onAddFiles}>
            <Plus className="h-3.5 w-3.5" />
            Add files
          </button>
          {onClear ? (
            <button type="button" className="btn btn-ghost btn-sm" onClick={onClear}>
              Clear
            </button>
          ) : null}
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={onRun}
            disabled={starting || Boolean(disabledReason)}
            title={disabledReason || undefined}
          >
            {starting ? <Spinner className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
            Translate {files.length} document{files.length === 1 ? '' : 's'}
          </button>
        </div>
      </div>
      {disabledReason ? (
        <p className="mt-2 text-[11px] leading-relaxed text-warning">{disabledReason}</p>
      ) : null}
      <ul className="mt-3 divide-y divide-border/60 overflow-hidden rounded-xl border border-border/70 bg-panel/45">
        {files.map((file, index) => (
          <li
            key={file.id}
            className="flex min-w-0 items-center gap-3 px-3 py-2.5"
            data-testid="queued-file"
          >
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-border/80 bg-panel2/60 text-accent">
              <FileKindIcon format={file.format} />
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[12px] font-medium text-ink" title={file.name}>
                {file.name}
              </p>
              <p className="mt-0.5 truncate text-[10.5px] text-faint">
                {index + 1}. {file.format}
                {formatFileSize(file.size) ? ` · ${formatFileSize(file.size)}` : ''}
                {' · '}Queued
              </p>
            </div>
            <button
              type="button"
              className="icon-btn-sm shrink-0"
              onClick={() => onRemove(file.id)}
              aria-label={`Remove ${file.name}`}
              title={`Remove ${file.name}`}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

const STATE_LABELS: Record<DocumentState, string> = {
  queued: 'Queued',
  parsing: 'Parsing',
  translating: 'Translating',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
};

const STATE_TONES: Record<DocumentState, string> = {
  queued: 'text-faint',
  parsing: 'text-accent',
  translating: 'text-accent',
  completed: 'text-success',
  failed: 'text-danger',
  cancelled: 'text-faint',
};

function StateIcon({ state }: { state: DocumentState }) {
  if (state === 'completed') return <CheckCircle2 className="h-3.5 w-3.5 text-success" />;
  if (state === 'failed') return <AlertTriangle className="h-3.5 w-3.5 text-danger" />;
  if (state === 'cancelled') return <CircleSlash className="h-3.5 w-3.5 text-faint" />;
  if (state === 'parsing' || state === 'translating') {
    return <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" />;
  }
  return <FileText className="h-3.5 w-3.5 text-faint" />;
}

export function BatchItemProgress({ item }: { item: BatchItemSummary }) {
  const active = item.state === 'parsing' || item.state === 'translating';
  return (
    <div className="relative mt-1.5 h-1 overflow-hidden rounded-full bg-panel3">
      <div
        className={cn(
          'h-full rounded-full transition-[width] duration-500 ease-out',
          item.state === 'completed'
            ? 'bg-success'
            : item.state === 'failed'
              ? 'bg-danger'
              : item.state === 'cancelled'
                ? 'bg-faint'
                : 'bg-gradient-to-r from-accent/75 to-accent',
        )}
        style={{ width: `${item.state === 'completed' ? 100 : Math.max(0, item.progress)}%` }}
      />
      {active ? (
        <div
          className="pointer-events-none absolute inset-0 animate-[shimmer_1.5s_linear_infinite] bg-[linear-gradient(90deg,transparent,rgb(255_255_255/0.18),transparent)] bg-[length:200%_100%]"
          aria-hidden="true"
        />
      ) : null}
    </div>
  );
}

interface BatchQueuePanelProps {
  batch: BatchSummary;
  viewItemId: string | null;
  onSelectItem: (itemId: string | null) => void;
  onCancelBatch: () => void;
  onCancelItem: (itemId: string) => void;
  onRetryItem: (itemId: string) => void;
  onRetryFailed: () => void;
  cancelling?: boolean;
  retrying?: boolean;
}

export function overallBatchProgress(batch: BatchSummary): number {
  if (!batch.documents.length) return 0;
  let processed = 0;
  for (const item of batch.documents) {
    if (item.state === 'completed' || item.state === 'failed' || item.state === 'cancelled') {
      processed += 1;
    } else if (item.state === 'translating') {
      processed += Math.max(0, Math.min(1, item.progress / 100));
    } else if (item.state === 'parsing') {
      processed += 0.05;
    }
  }
  return Math.round((processed / batch.documents.length) * 100);
}

function batchStatusLabel(batch: BatchSummary): string {
  if (batch.status === 'completed') return 'Queue complete';
  if (batch.status === 'partial') return 'Queue finished with some failures';
  if (batch.status === 'cancelled') return 'Queue cancelled';
  if (batch.status === 'error') return 'Queue failed';
  if (batch.pending_documents === 0) return 'Finishing queue';
  return 'Queue running';
}

export function BatchQueuePanel({
  batch,
  viewItemId,
  onSelectItem,
  onCancelBatch,
  onCancelItem,
  onRetryItem,
  onRetryFailed,
  cancelling,
  retrying,
}: BatchQueuePanelProps) {
  const detailsRef = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      const details = detailsRef.current;
      if (details?.open && !details.contains(event.target as Node)) details.open = false;
    };
    document.addEventListener('pointerdown', closeOutside);
    return () => document.removeEventListener('pointerdown', closeOutside);
  }, []);
  const running = batch.status === 'running';
  const total = batch.total_documents;
  const active = batch.documents.find((item) => item.state === 'parsing' || item.state === 'translating');
  const current = active?.position || batch.current_index || batch.documents.find((item) => item.state === 'queued')?.position || 1;
  const percent = overallBatchProgress(batch);
  const retryable = batch.failed_documents + batch.cancelled_documents;


  return (
    <details ref={detailsRef} className="group relative z-20 shrink-0 border-b border-border/70 bg-panel/25" data-testid="batch-queue"
      onKeyDown={(event) => {
        if (event.key === 'Escape' && detailsRef.current?.open) {
          detailsRef.current.open = false;
          detailsRef.current.querySelector('summary')?.focus();
          event.stopPropagation();
        }
      }}>
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-3 text-xs md:px-5" aria-label="Queue details">
        {running ? <Loader2 className="h-4 w-4 shrink-0 animate-spin text-accent" /> : retryable ? <AlertTriangle className="h-4 w-4 shrink-0 text-warning" /> : <CheckCircle2 className="h-4 w-4 shrink-0 text-success" />}
        <span className="min-w-0 flex-1 truncate font-medium text-ink" aria-live="polite">
          {batch.completed_documents}/{total} completed{batch.failed_documents ? ` · ${batch.failed_documents} failed` : ''}{batch.cancelled_documents ? ` · ${batch.cancelled_documents} cancelled` : ''}{running ? ` · ${percent}%` : ''}
        </span>
        <span className="shrink-0 text-muted">Details</span>
        <ChevronDown className="h-4 w-4 shrink-0 text-muted group-open:rotate-180" />
      </summary>
      <div className="absolute inset-x-0 top-full max-h-[55dvh] overflow-y-auto border-b border-border bg-panel px-3 py-3 shadow-lift md:px-5" aria-label="Document queue">
      <p className="mb-2 break-all text-[11px] text-muted">{batch.provider}{batch.model ? ` · ${batch.model}` : ''}</p>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
        <div className="min-w-[220px] flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="inline-flex items-center gap-1.5 text-[11.5px] font-medium text-ink" aria-live="polite">
              {running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" />
              ) : batch.status === 'completed' ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-success" />
              ) : batch.status === 'cancelled' ? (
                <CircleSlash className="h-3.5 w-3.5 text-faint" />
              ) : (
                <AlertTriangle className="h-3.5 w-3.5 text-warning" />
              )}
              {batchStatusLabel(batch)}
            </span>
            <span className="font-mono text-[10px] tabular-nums text-faint">
              {running ? `Document ${Math.max(1, current)} of ${total}` : `${total} document${total === 1 ? '' : 's'}`}
              {` · ${batch.completed_documents} completed · ${batch.failed_documents} failed`}
              {batch.cancelled_documents ? ` · ${batch.cancelled_documents} cancelled` : ''}
            </span>
          </div>
          <div className="relative mt-2 h-1.5 overflow-hidden rounded-full bg-panel3">
            <div
              className={cn(
                'h-full rounded-full transition-[width] duration-500 ease-out',
                batch.status === 'completed'
                  ? 'bg-success'
                  : batch.status === 'cancelled'
                    ? 'bg-faint'
                    : batch.status === 'error'
                      ? 'bg-danger'
                      : 'bg-gradient-to-r from-accent/75 to-accent',
              )}
              style={{ width: `${batch.status === 'completed' ? 100 : Math.max(percent, running && percent === 0 ? 5 : 0)}%` }}
            />
            {running ? (
              <div
                className="pointer-events-none absolute inset-0 animate-[shimmer_1.5s_linear_infinite] bg-[linear-gradient(90deg,transparent,rgb(255_255_255/0.18),transparent)] bg-[length:200%_100%]"
                aria-hidden="true"
              />
            ) : null}
          </div>
          {batch.error && !batch.documents.some((item) => item.error === batch.error) ? (
            <p className="mt-1.5 line-clamp-2 text-[11px] leading-relaxed text-warning" title={batch.error}>
              {batch.error}
            </p>
          ) : null}
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {running ? (
            <button type="button" className="btn btn-danger btn-xs" onClick={onCancelBatch} disabled={cancelling}>
              {cancelling ? <Spinner className="h-3 w-3" /> : <Ban className="h-3 w-3" />}
              Cancel queue
            </button>
          ) : retryable > 0 ? (
            <button type="button" className="btn btn-secondary btn-xs" onClick={onRetryFailed} disabled={retrying}>
              {retrying ? <Spinner className="h-3 w-3" /> : <RotateCcw className="h-3 w-3" />}
              Retry failed ({retryable})
            </button>
          ) : null}
        </div>
      </div>

      <ul
        className="mt-3 grid gap-1.5 pr-0.5 sm:grid-cols-2 xl:grid-cols-3"
        aria-label="Documents in queue"
      >
        {batch.documents.map((item) => {
          const active = viewItemId === item.item_id;
          const canView = Boolean(item.history_id) && (item.state === 'completed' || item.state === 'failed' || item.state === 'cancelled');
          const cancelable = item.state === 'queued' || item.state === 'parsing' || item.state === 'translating';
          const retryableItem = item.state === 'failed' || item.state === 'cancelled';
          return (
            <li key={item.item_id}>
              <div
                className={cn(
                  'flex min-w-0 items-center gap-2 rounded-xl border px-2.5 py-2 transition-colors',
                  active
                    ? 'border-accent/45 bg-accent/[0.07]'
                    : 'border-border/70 bg-panel/45 hover:border-border',
                )}
                data-testid="batch-item"
                data-state={item.state}
              >
                <button
                  type="button"
                  className="flex min-w-0 flex-1 items-center gap-2 text-left disabled:cursor-default"
                  onClick={() => {
                    if (canView) {
                      onSelectItem(item.item_id === viewItemId ? null : item.item_id);
                      if (detailsRef.current) detailsRef.current.open = false;
                    }
                  }}
                  disabled={!canView}
                  title={canView ? `Inspect ${item.title || item.filename || 'document'}` : `${item.title || item.filename || 'Document'} · ${STATE_LABELS[item.state]}`}
                >
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-border/70 bg-panel2/55">
                    <StateIcon state={item.state} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[11.5px] font-medium text-ink">
                      {item.position}. {item.title || item.filename || 'Document'}
                    </span>
                    <span className="mt-0.5 flex items-center gap-1.5 text-[10px] text-faint">
                      <span className={cn('font-medium', STATE_TONES[item.state])}>{STATE_LABELS[item.state]}</span>
                      <span className="truncate">
                        {item.format ? item.format.toUpperCase() : 'FILE'}
                        {formatFileSize(item.size) ? ` · ${formatFileSize(item.size)}` : ''}
                      </span>
                      {item.state === 'translating' && (item.total_translatable_words ?? 0) > 0 ? (
                        <span className="shrink-0 font-mono tabular-nums">
                          {formatNumber(item.translated_words ?? 0)}/{formatNumber(item.total_translatable_words ?? 0)} words · {item.progress}%
                        </span>
                      ) : item.state === 'translating' && item.total_translatable_blocks > 0 ? (
                        <span className="shrink-0 font-mono tabular-nums">
                          {item.translated_blocks}/{item.total_translatable_blocks} · {item.progress}%
                        </span>
                      ) : null}
                    </span>
                    {item.state === 'translating' || item.state === 'parsing' ? (
                      <BatchItemProgress item={item} />
                    ) : null}
                    {item.error ? (
                      <span className="mt-1 block break-words text-[10px] leading-relaxed text-danger/90">
                        {item.error}
                      </span>
                    ) : null}
                  </span>
                </button>
                {cancelable ? (
                  <button
                    type="button"
                    className="icon-btn shrink-0 min-h-10"
                    onClick={() => onCancelItem(item.item_id)}
                    aria-label={`Cancel ${item.title || item.filename || 'document'}`}
                    title="Cancel this document"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                ) : retryableItem && !running ? (
                  <button
                    type="button"
                    className="icon-btn shrink-0 min-h-10"
                    onClick={() => onRetryItem(item.item_id)}
                    disabled={retrying}
                    aria-label={`Retry ${item.title || item.filename || 'document'}`}
                    title="Retry this document"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                  </button>
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
      </div>
    </details>
  );
}
