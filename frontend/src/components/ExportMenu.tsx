import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Download } from 'lucide-react';
import type { DocumentState, ExportFormat, OutputBlock, ParsedDocument } from '../types';
import { api } from '../lib/api';
import { cn } from '../lib/utils';
import { useToast } from './Toasts';
import { Select, Spinner } from './ui';

export interface ExportBatchDocument {
  itemId: string;
  jobId: string | null;
  title: string;
  state: DocumentState;
}

export interface ExportBatch {
  id: string;
  title: string;
  targetLanguage: string | null;
  documents: ExportBatchDocument[];
}

interface ExportMenuProps {
  document: ParsedDocument | null;
  outputBlocks: OutputBlock[];
  jobId: string | null;
  title: string;
  targetLanguage: string | null;
  formats: ExportFormat[];
  defaultFormatId: string;
  disabled: boolean;
  beforeExport?: () => Promise<void>;
  disabledReason?: string;
  batch?: ExportBatch | null;
  defaultScope?: 'batch' | 'document';
  selectedItemId?: string | null;
}

type ExportScope = 'batch' | 'document';

export function quickExportDocumentId(
  documents: ExportBatchDocument[],
  selectedItemId: string | null,
): string {
  const available = documents.filter((doc) => Boolean(doc.jobId));
  return selectedItemId
    ? available.find((doc) => doc.itemId === selectedItemId)?.itemId || ''
    : available[0]?.itemId || '';
}

function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = 'noopener';
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export function ExportMenu({
  document: parsedDocument,
  outputBlocks,
  jobId,
  title,
  targetLanguage,
  formats,
  defaultFormatId,
  disabled,
  beforeExport,
  disabledReason,
  batch = null,
  defaultScope = 'batch',
  selectedItemId = null,
}: ExportMenuProps) {
  const { toast } = useToast();
  const [open, setOpen] = useState(false);
  const [busyFormat, setBusyFormat] = useState<string | null>(null);
  const [scope, setScope] = useState<ExportScope>(batch ? defaultScope : 'document');
  const [selectedDocId, setSelectedDocId] = useState<string>(
    selectedItemId || batch?.documents.find((doc) => doc.jobId)?.itemId || '',
  );
  const rootRef = useRef<HTMLDivElement>(null);

  const defaultFormat = useMemo(
    () => formats.find((format) => format.id === defaultFormatId) || formats[0],
    [formats, defaultFormatId],
  );

  const exportableDocuments = useMemo(
    () => (batch?.documents || []).filter((doc) => Boolean(doc.jobId)),
    [batch],
  );
  const completedCount = useMemo(
    () => (batch?.documents || []).filter((doc) => doc.state === 'completed').length,
    [batch],
  );

  const defaultDocId = quickExportDocumentId(exportableDocuments, selectedItemId);
  const quickScope = batch ? defaultScope : 'document';

  function toggleMenu() {
    if (!open) {
      setScope(quickScope);
      setSelectedDocId(defaultDocId || exportableDocuments[0]?.itemId || '');
    }
    setOpen(!open);
  }

  useEffect(() => {
    if (!open) return;
    function handlePointerDown(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(false);
    }
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  async function handleExport(formatId: string, exportScope: ExportScope, documentId: string) {
    setOpen(false);
    if (disabled || busyFormat) return;
    setBusyFormat(formatId);
    try {
      await beforeExport?.();
      let result: { blob: Blob; filename: string; notice?: string };
      if (batch && exportScope === 'batch') {
        result = await api.exportDocument({
          format: formatId,
          batch_id: batch.id,
          title: batch.title,
          target_language: batch.targetLanguage || undefined,
        });
      } else if (batch && exportScope === 'document') {
        const chosen = exportableDocuments.find((doc) => doc.itemId === documentId);
        if (!chosen?.jobId) {
          throw new Error('Choose a completed document to export.');
        }
        result = await api.exportDocument({
          format: formatId,
          job_id: chosen.jobId,
          title: chosen.title,
          target_language: batch.targetLanguage || undefined,
        });
      } else {
        if (!parsedDocument) {
          throw new Error('There is no document to export.');
        }
        result = await api.exportDocument({
          format: formatId,
          job_id: jobId || undefined,
          document: parsedDocument,
          output_blocks: outputBlocks,
          title,
          target_language: targetLanguage || undefined,
        });
      }
      const { blob, filename, notice } = result;
      triggerDownload(blob, filename);
      const format = formats.find((item) => item.id === formatId);
      toast({
        kind: 'success',
        title: `Exported ${format?.label || formatId}`,
        description: filename,
      });
      if (notice) {
        toast({
          kind: 'info',
          title: 'Export note',
          description: notice,
        });
      }
    } catch (error) {
      toast({
        kind: 'error',
        title: 'Export failed',
        description: error instanceof Error ? error.message : 'The file could not be generated.',
      });
    } finally {
      setBusyFormat(null);
    }
  }

  if (!defaultFormat) return null;

  const scopedDisabled = batch
    ? quickScope === 'batch'
      ? completedCount === 0
      : !defaultDocId
    : false;
  const effectiveDisabled = disabled || scopedDisabled;

  return (
    <div
      ref={rootRef}
      className="relative"
      title={disabled ? disabledReason : undefined}
    >
      <div className="flex items-stretch">
        <button
          type="button"
          className="btn btn-primary btn-sm min-h-11 rounded-r-none pr-3 md:min-h-0"
          onClick={() => handleExport(defaultFormat.id, quickScope, defaultDocId)}
          disabled={effectiveDisabled || Boolean(busyFormat)}
        >
          {busyFormat === defaultFormat.id ? (
            <Spinner className="h-3.5 w-3.5" />
          ) : (
            <Download className="h-3.5 w-3.5" />
          )}
          <span className="hidden sm:inline">Export</span>
          <span className="font-mono text-[10.5px] opacity-75">.{defaultFormat.extension}</span>
        </button>
        <button
          type="button"
          className="btn btn-primary btn-sm min-h-11 rounded-l-none border-l border-accentink/20 px-2 md:min-h-0"
          onClick={toggleMenu}
          disabled={disabled || Boolean(busyFormat)}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label="Choose another export format"
          title="Choose another export format"
        >
          <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', open && 'rotate-180')} />
        </button>
      </div>

      {open ? (
        <div className="menu-panel right-0 top-[calc(100%+8px)] w-[292px] max-w-[calc(100vw-24px)]" role="menu">
          {batch ? (
            <div className="px-1.5 pb-2 pt-1">
              <p className="section-label px-1 pb-1.5">Export scope</p>
              <div
                className="flex items-center gap-0.5 rounded-lg border border-border/70 bg-panel2/55 p-0.5"
                role="group"
                aria-label="Export scope"
              >
                <button
                  type="button"
                  role="menuitemradio"
                  aria-checked={scope === 'batch'}
                  className={cn(
                    'flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-md px-2 text-[10.5px] font-medium transition-colors',
                    scope === 'batch' ? 'bg-panel text-ink shadow-sm' : 'text-muted hover:text-ink',
                  )}
                  onClick={() => setScope('batch')}
                >
                  Complete batch
                  <span className="rounded-full bg-accent/10 px-1.5 py-0.5 font-mono text-[9px] text-accent">
                    {completedCount}
                  </span>
                </button>
                <button
                  type="button"
                  role="menuitemradio"
                  aria-checked={scope === 'document'}
                  disabled={exportableDocuments.length === 0}
                  className={cn(
                    'flex min-h-9 flex-1 items-center justify-center rounded-md px-2 text-[10.5px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40',
                    scope === 'document' ? 'bg-panel text-ink shadow-sm' : 'text-muted hover:text-ink',
                  )}
                  onClick={() => setScope('document')}
                >
                  Single document
                </button>
              </div>
              {scope === 'document' ? (
                <Select
                  aria-label="Document to export"
                  value={selectedDocId || exportableDocuments[0]?.itemId || ''}
                  onChange={(event) => setSelectedDocId(event.target.value)}
                  wrapperClassName="mt-2"
                  className="min-h-9 py-1.5 pl-2.5 pr-8 text-[11.5px]"
                >
                  {exportableDocuments.map((doc) => (
                    <option key={doc.itemId} value={doc.itemId}>
                      {doc.title}
                      {doc.state === 'completed' ? '' : ` · ${doc.state}`}
                    </option>
                  ))}
                </Select>
              ) : null}
            </div>
          ) : null}
          <p className="section-label px-2.5 pb-1.5 pt-1">
            {batch && scope === 'batch' ? 'Export complete batch' : 'Export translated document'}
          </p>
          {formats.map((format) => (
            <button
              key={format.id}
              type="button"
              role="menuitem"
              className="menu-item min-h-11 justify-between md:min-h-0"
              onClick={() => handleExport(format.id, scope, selectedDocId)}
              disabled={scope === "batch" && Boolean(batch) && completedCount === 0}
            >
              <span className="flex min-w-0 items-center gap-2">
                <span className="w-9 shrink-0 font-mono text-[9.5px] uppercase tracking-[0.05em] text-accent">
                  .{format.extension}
                </span>
                <span className="truncate">{format.label.replace(/\s*\([^)]*\)\s*$/, '')}</span>
              </span>
              {format.id === defaultFormat.id ? (
                <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-accent/10 px-1.5 py-0.5 text-[9px] font-medium text-accent">
                  <Check className="h-2.5 w-2.5" />
                  Default
                </span>
              ) : null}
            </button>
          ))}
          <p className="px-2.5 pb-1 pt-1.5 text-[10px] leading-relaxed text-faint">
            {batch
              ? 'The complete batch contains every completed document in queue order. Choose Single document to export just one file.'
              : 'The original format is selected by default and preserves the source layout, styles, and images. Other formats remain available.'}
          </p>
        </div>
      ) : null}
    </div>
  );
}
