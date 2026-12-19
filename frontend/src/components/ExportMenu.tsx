import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Download } from 'lucide-react';
import type { ExportFormat, OutputBlock, ParsedDocument } from '../types';
import { api } from '../lib/api';
import { cn } from '../lib/utils';
import { useToast } from './Toasts';
import { Spinner } from './ui';

interface ExportMenuProps {
  document: ParsedDocument;
  outputBlocks: OutputBlock[];
  jobId: string | null;
  title: string;
  targetLanguage: string | null;
  formats: ExportFormat[];
  defaultFormatId: string;
  disabled: boolean;
  disabledReason?: string;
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
  disabledReason,
}: ExportMenuProps) {
  const { toast } = useToast();
  const [open, setOpen] = useState(false);
  const [busyFormat, setBusyFormat] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);

  const defaultFormat = useMemo(
    () => formats.find((format) => format.id === defaultFormatId) || formats[0],
    [formats, defaultFormatId],
  );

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

  async function handleExport(formatId: string) {
    setOpen(false);
    if (disabled || busyFormat) return;
    setBusyFormat(formatId);
    try {
      const { blob, filename, notice } = await api.exportDocument({
        format: formatId,
        job_id: jobId || undefined,
        document: parsedDocument,
        output_blocks: outputBlocks,
        title,
        target_language: targetLanguage || undefined,
      });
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

  return (
    <div ref={rootRef} className="relative" title={disabled ? disabledReason : undefined}>
      <div className="flex items-stretch">
        <button
          type="button"
          className="btn btn-primary btn-sm min-h-11 rounded-r-none pr-3 md:min-h-0"
          onClick={() => handleExport(defaultFormat.id)}
          disabled={disabled || Boolean(busyFormat)}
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
          onClick={() => setOpen((value) => !value)}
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
        <div className="menu-panel right-0 top-[calc(100%+8px)] w-[268px] max-w-[calc(100vw-24px)]" role="menu">
          <p className="section-label px-2.5 pb-1.5 pt-1">Export translated document</p>
          {formats.map((format) => (
            <button
              key={format.id}
              type="button"
              role="menuitem"
              className="menu-item min-h-11 justify-between md:min-h-0"
              onClick={() => handleExport(format.id)}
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
            The original format is selected by default and preserves the source layout, styles, and images.
            Other formats remain available.
          </p>
        </div>
      ) : null}
    </div>
  );
}
