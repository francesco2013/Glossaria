import { FileText, FileUp, Image as ImageIcon, Loader2 } from 'lucide-react';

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

interface ReadingOverlayProps {
  filename?: string | null;
  size?: number | null;
  kind?: ReadingKind;
  stage?: ReadingStage;
}

export function ReadingOverlay({
  filename,
  size,
  kind = 'document',
  stage = 'reading',
}: ReadingOverlayProps) {
  const { title, detail } = readingCopy(kind, stage);
  const sizeLabel = formatFileSize(size);
  const Icon =
    stage === 'translation' ? FileUp : kind === 'image' ? ImageIcon : FileText;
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
          {stage === 'translation' ? 'Preparing provider' : 'Local processing'}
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
            {sizeLabel ? (
              <p className="mt-0.5 font-mono text-[10px] text-faint">{sizeLabel} received</p>
            ) : null}
          </div>
        ) : null}
        <div className="mt-4 h-2 overflow-hidden rounded-full bg-panel3" aria-hidden="true">
          <div className="h-full w-1/2 animate-[shimmer_1.4s_linear_infinite] rounded-full bg-gradient-to-r from-accent/30 via-accent to-accent/30 bg-[length:200%_100%]" />
        </div>
      </div>
    </div>
  );
}
