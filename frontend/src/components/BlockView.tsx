import {
  memo,
  useLayoutEffect,
  useRef,
} from 'react';
import type { ReactNode } from 'react';
import {
  AlertTriangle,
  CircleSlash,
  Loader2,
  RotateCcw,
} from 'lucide-react';
import type { Block, OutputBlock } from '../types';
import { cn, tableRowsText } from '../lib/utils';
import { CopyButton } from './ui';

type AnyBlock = Block | OutputBlock;

interface BlockViewProps {
  index: number;
  side: 'source' | 'target';
  block: AnyBlock;
  marker: string;
  isHovered: boolean;
  isActive: boolean;
  editable: boolean;
  canRetry: boolean;
  targetDir: 'auto' | 'ltr' | 'rtl';
  onHover: (index: number | null) => void;
  onEditText: (index: number, text: string) => void;
  onEditRows: (index: number, rows: string[][]) => void;
  onRetryBlock: (index: number) => void;
}

/* ------------------------------------------------------------------ */
/* Contenteditable text with plain-text paste and safe Enter/Escape.  */
/* ------------------------------------------------------------------ */
interface EditableTextProps {
  value: string;
  editable: boolean;
  className?: string;
  dir?: 'auto' | 'ltr' | 'rtl';
  as?: 'div' | 'span';
  onCommit?: (next: string) => void;
  ariaLabel?: string;
  title?: string;
  placeholder?: string;
}

function EditableText({
  value,
  editable,
  className,
  dir = 'auto',
  as = 'div',
  onCommit,
  ariaLabel,
  title,
}: EditableTextProps) {
  const ref = useRef<HTMLElement>(null);

  useLayoutEffect(() => {
    const element = ref.current;
    if (!editable || !element) return;
    if (document.activeElement === element) return;
    if (element.innerText !== value) {
      element.innerText = value;
    }
  }, [value, editable]);

  const Tag = as as 'div';

  if (!editable) {
    return <Tag dir={dir} className={cn('doc-edit whitespace-pre-wrap break-words', className)}>{value}</Tag>;
  }

  return (
    <Tag
      ref={ref as never}
      dir={dir}
      contentEditable={editable}
      suppressContentEditableWarning
      spellCheck={editable}
      role={editable ? 'textbox' : undefined}
      aria-multiline={editable || undefined}
      aria-label={editable ? ariaLabel : undefined}
      title={title}
      tabIndex={editable ? 0 : undefined}
      onPaste={(event) => {
        if (!editable) return;
        event.preventDefault();
        const text = event.clipboardData.getData('text/plain');
        if (text) document.execCommand('insertText', false, text);
      }}
      onBlur={(event) => {
        if (!editable || !onCommit) return;
        const next = event.currentTarget.innerText.replace(/\u00a0/g, ' ').replace(/\n+$/g, '');
        if (next !== value) onCommit(next);
      }}
      onKeyDown={(event) => {
        if (!editable) return;
        if (event.key === 'Escape') {
          event.preventDefault();
          if (ref.current) ref.current.innerText = value;
          ref.current?.blur();
        } else if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
          event.preventDefault();
          ref.current?.blur();
        }
      }}
      className={cn('doc-edit whitespace-pre-wrap', editable ? 'min-h-[1.25em]' : undefined, className)}
    />
  );
}

/* ------------------------------------------------------------------ */
/* Small metadata chips                                                */
/* ------------------------------------------------------------------ */
function BlockMeta({ block }: { block: AnyBlock }) {
  const attrs = block.attrs || {};
  const chips: Array<{ label: string; tone?: 'accent' | 'muted' }> = [];
  if (typeof attrs.sheet_name === 'string' && attrs.sheet_name) {
    chips.push({ label: `Sheet · ${attrs.sheet_name}` });
  }
  if (attrs.speaker_notes) chips.push({ label: 'Speaker notes' });
  if (attrs.ocr) chips.push({ label: 'OCR' });
  if (attrs.frontmatter) chips.push({ label: 'Front matter' });
  if (block.type === 'code' && typeof attrs.language === 'string' && attrs.language) {
    chips.push({ label: attrs.language, tone: 'accent' });
  }
  if (!chips.length) return null;
  return (
    <div className="mb-2 flex flex-wrap items-center gap-1.5">
      {chips.map((chip) => (
        <span
          key={chip.label}
          className={cn('chip text-[9.5px]', chip.tone === 'accent' && 'border-accent/25 bg-accent/10 text-accent')}
        >
          {chip.label}
        </span>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Table                                                               */
/* ------------------------------------------------------------------ */
function EditableCell({
  value,
  editable,
  onCommit,
  ariaLabel,
}: {
  value: string;
  editable: boolean;
  onCommit: (next: string) => void;
  ariaLabel: string;
}) {
  return (
    <EditableText
      as="span"
      value={value}
      editable={editable}
      dir="auto"
      ariaLabel={ariaLabel}
      title={editable ? 'Click to edit this cell' : undefined}
      className="doc-cell-edit"
      onCommit={(next) => {
        const cleaned = next.trim();
        if (cleaned !== value) onCommit(cleaned);
      }}
    />
  );
}

function TableContent({
  block,
  editable,
  dir,
  onEditRows,
}: {
  block: AnyBlock;
  editable: boolean;
  dir: 'auto' | 'ltr' | 'rtl';
  onEditRows: (rows: string[][]) => void;
}) {
  const rows = block.rows || [];
  if (!rows.length) return null;
  const width = Math.max(...rows.map((row) => row.length), 1);
  const padded = rows.map((row) => [...row, ...Array.from({ length: width - row.length }, () => '')]);
  let headerRows = 0;
  const rawHeader = Number(block.attrs?.header_rows || 0);
  if (Number.isFinite(rawHeader)) headerRows = Math.max(0, Math.min(padded.length, rawHeader));

  function commitCell(rowIndex: number, columnIndex: number, next: string) {
    const nextRows = padded.map((row) => [...row]);
    nextRows[rowIndex][columnIndex] = next;
    onEditRows(nextRows);
  }

  const renderRow = (row: string[], rowIndex: number, header: boolean) => (
    <tr key={rowIndex} className={header ? 'bg-panel2/75' : undefined}>
      {row.map((cell, columnIndex) => {
        const cellContent = (
          <EditableCell
            value={cell}
            editable={editable}
            ariaLabel={`Edit translated table cell, row ${rowIndex + 1}, column ${columnIndex + 1}`}
            onCommit={(next) => commitCell(rowIndex, columnIndex, next)}
          />
        );
        if (header) {
          return (
            <th
              key={columnIndex}
              scope="col"
              className="border-l border-b border-border px-3 py-2 text-start align-top text-[11.5px] font-semibold uppercase tracking-[0.06em] text-ink first:border-l-0"
            >
              {cellContent}
            </th>
          );
        }
        return (
          <td
            key={columnIndex}
            className="border-l border-t border-border/50 px-3 py-2 text-start align-top text-[12.5px] leading-relaxed text-ink/90 first:border-l-0"
          >
            {cellContent}
          </td>
        );
      })}
    </tr>
  );

  return (
    <div
      className="overflow-x-auto rounded-lg border border-border/80 bg-panel/35"
      dir={dir === 'auto' ? undefined : dir}
    >
      <table className="w-full min-w-[280px] border-collapse text-left">
        {headerRows > 0 ? (
          <thead>{padded.slice(0, headerRows).map((row, index) => renderRow(row, index, true))}</thead>
        ) : null}
        {headerRows < padded.length ? (
          <tbody>
            {padded
              .slice(headerRows)
              .map((row, index) => renderRow(row, headerRows + index, false))}
          </tbody>
        ) : null}
      </table>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Shared block content                                                */
/* ------------------------------------------------------------------ */
function headingClass(level: number | null | undefined): string {
  const value = level || 1;
  if (value <= 1) {
    return 'font-display text-[26px] font-medium leading-[1.18] tracking-[-0.018em] text-ink md:text-[30px]';
  }
  if (value === 2) {
    return 'font-display text-[22px] font-medium leading-[1.22] tracking-[-0.012em] text-ink md:text-[24px]';
  }
  if (value === 3) {
    return 'font-display text-[19px] font-medium leading-snug tracking-[-0.005em] text-ink';
  }
  return 'font-sans text-[11.5px] font-semibold uppercase leading-relaxed tracking-[0.13em] text-muted';
}

function BlockContent({
  block,
  editable,
  marker,
  dir,
  onEditText,
  onEditRows,
}: {
  block: AnyBlock;
  editable: boolean;
  marker: string;
  dir: 'auto' | 'ltr' | 'rtl';
  onEditText: (text: string) => void;
  onEditRows: (rows: string[][]) => void;
}) {
  const kind = block.type;
  const text = block.text || '';

  if (kind === 'code') {
    return (
      <pre
        dir="ltr"
        className="overflow-x-auto rounded-lg border border-border/70 bg-panel2/65 px-3.5 py-3 font-mono text-[11.5px] leading-[1.65] text-ink/85"
      >
        <code>{text}</code>
      </pre>
    );
  }

  if (kind === 'table') {
    return <TableContent block={block} editable={editable} dir={dir} onEditRows={onEditRows} />;
  }

  if (kind === 'heading') {
    return (
      <div role="heading" aria-level={Math.max(1, Math.min(6, block.level || 1))}>
        <EditableText
          value={text}
          editable={editable}
          dir={dir}
          className={cn(headingClass(block.level), editable && 'min-h-[1.2em]')}
          onCommit={onEditText}
          ariaLabel="Edit translated heading"
          title={editable ? 'Click to edit this heading' : undefined}
        />
      </div>
    );
  }

  if (kind === 'list_item') {
    const level = Math.max(1, block.level || 1);
    return (
      <div
        className="flex items-start gap-2"
        style={{ paddingInlineStart: `${Math.min(8, level - 1) * 1.15}rem` }}
      >
        <span className="mt-[0.34em] w-5 shrink-0 select-none text-end font-sans text-[12px] font-semibold leading-none text-accent">
          {marker}
        </span>
        <EditableText
          value={text}
          editable={editable}
          dir={dir}
          className="min-w-0 flex-1 font-display text-[16.5px] leading-[1.7] text-ink/95"
          onCommit={onEditText}
          ariaLabel="Edit translated list item"
          title={editable ? 'Click to edit this list item' : undefined}
        />
      </div>
    );
  }

  if (kind === 'subtitle') {
    const start = block.start ? String(block.start).replace(',', '.') : null;
    const end = block.end ? String(block.end).replace(',', '.') : null;
    return (
      <div className="rounded-lg border-l-2 border-border bg-panel2/35 px-3 py-2.5">
        {start && end ? (
          <div className="mb-1 font-mono text-[10px] tracking-tight text-accent/90">
            {start} <span className="text-faint">→</span> {end}
          </div>
        ) : null}
        <EditableText
          value={text}
          editable={editable}
          dir={dir}
          className="font-display text-[16px] leading-[1.65] text-ink/95"
          onCommit={onEditText}
          ariaLabel="Edit translated subtitle cue"
          title={editable ? 'Click to edit this subtitle cue' : undefined}
        />
      </div>
    );
  }

  if (kind === 'key_value') {
    const showKey = Boolean(block.key_path) && !block.attrs?.definition_term;
    return (
      <div>
        {showKey ? (
          <div className="mb-1 break-all font-mono text-[10px] leading-relaxed text-accent/90">{block.key_path}</div>
        ) : null}
        <EditableText
          value={text}
          editable={editable}
          dir={dir}
          className="font-display text-[15.5px] leading-[1.7] text-ink/95"
          onCommit={onEditText}
          ariaLabel="Edit translated value"
          title={editable ? 'Click to edit this translation' : undefined}
        />
      </div>
    );
  }

  if (kind === 'quote') {
    return (
      <blockquote className="border-l-2 border-accent/50 pl-4">
        <EditableText
          value={text}
          editable={editable}
          dir={dir}
          className="font-display text-[16.5px] italic leading-[1.72] text-ink/80"
          onCommit={onEditText}
          ariaLabel="Edit translated quotation"
          title={editable ? 'Click to edit this quotation' : undefined}
        />
      </blockquote>
    );
  }

  if (kind === 'caption') {
    return (
      <EditableText
        value={text}
        editable={editable}
        dir={dir}
        className="font-display text-[14px] italic leading-relaxed text-muted"
        onCommit={onEditText}
        ariaLabel="Edit translated caption"
        title={editable ? 'Click to edit this caption' : undefined}
      />
    );
  }

  return (
    <EditableText
      value={text}
      editable={editable}
      dir={dir}
      className="font-display text-[16.5px] leading-[1.75] text-ink/95"
      onCommit={onEditText}
      ariaLabel="Edit translated paragraph"
      title={editable ? 'Click to edit this translation' : undefined}
    />
  );
}

/* ------------------------------------------------------------------ */
/* Skeleton                                                            */
/* ------------------------------------------------------------------ */
const BAR_WIDTHS = ['94%', '82%', '88%', '68%', '76%', '58%', '90%', '64%'];

function SkeletonLines({ rows = 3, seed = 0 }: { rows?: number; seed?: number }) {
  return (
    <div className="space-y-2.5" aria-hidden="true">
      {Array.from({ length: rows }).map((_, index) => (
        <div
          key={index}
          className="skeleton h-[11px]"
          style={{ width: BAR_WIDTHS[(seed + index * 2) % BAR_WIDTHS.length] }}
        />
      ))}
    </div>
  );
}

function SkeletonBlock({
  block,
  status,
  seed,
}: {
  block: AnyBlock;
  status: 'pending' | 'translating';
  seed: number;
}) {
  const kind = block.type;
  const label =
    status === 'translating' ? (
      <span className="inline-flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-accent">
        <Loader2 className="h-3 w-3 animate-spin" />
        Translating
      </span>
    ) : (
      <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-faint">Queued</span>
    );

  let body: ReactNode;
  if (kind === 'table') {
    const rowCount = Math.max(2, Math.min(5, (block.rows || []).length || 3));
    const columnCount = Math.max(2, Math.min(4, Math.max(...(block.rows || [['', '']]).map((row) => row.length), 2)));
    body = (
      <div className="grid gap-2 rounded-lg border border-border/70 bg-panel2/30 p-3" aria-hidden="true" style={{ gridTemplateColumns: `repeat(${columnCount}, minmax(0, 1fr))` }}>
        {Array.from({ length: rowCount * columnCount }).map((_, index) => (
          <div key={index} className="skeleton h-3.5" />
        ))}
      </div>
    );
  } else if (kind === 'heading') {
    body = (
      <div aria-hidden="true">
        <div className={cn('skeleton', (block.level || 1) <= 1 ? 'h-7 w-[62%]' : 'h-5 w-[48%]')} />
      </div>
    );
  } else if (kind === 'subtitle') {
    body = (
      <div aria-hidden="true" className="rounded-lg border-l-2 border-border bg-panel2/30 px-3 py-2.5">
        <div className="skeleton mb-2 h-2.5 w-32" />
        <SkeletonLines rows={2} seed={seed} />
      </div>
    );
  } else if (kind === 'list_item') {
    body = (
      <div className="flex items-start gap-2" aria-hidden="true" style={{ paddingInlineStart: `${Math.min(8, Math.max(1, block.level || 1) - 1) * 1.15}rem` }}>
        <div className="skeleton mt-1 h-3 w-4 shrink-0" />
        <div className="min-w-0 flex-1">
          <SkeletonLines rows={1 + (seed % 2)} seed={seed} />
        </div>
      </div>
    );
  } else if (kind === 'code') {
    body = (
      <div aria-hidden="true" className="rounded-lg border border-border/70 bg-panel2/40 p-3.5">
        <SkeletonLines rows={3} seed={seed} />
      </div>
    );
  } else {
    body = (
      <div aria-hidden="true">
        <SkeletonLines rows={kind === 'quote' || kind === 'caption' ? 2 : 3} seed={seed} />
      </div>
    );
  }

  return (
    <div>
      <div className="mb-2 flex items-center justify-between gap-2">
        {label}
        <span className="text-[10px] text-faint">Keep this structure</span>
      </div>
      {body}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Error / cancelled panel                                             */
/* ------------------------------------------------------------------ */
function BlockFailure({
  status,
  error,
  canRetry,
  onRetry,
}: {
  status: 'error' | 'cancelled' | 'pending';
  error?: string | null;
  canRetry: boolean;
  onRetry: () => void;
}) {
  const isError = status === 'error';
  const title = isError ? 'This block could not be translated' : 'This block has not been translated yet';
  const description = isError
    ? error || 'The provider returned an error without a message. Retry this block to try again.'
    : status === 'cancelled'
      ? 'The translation was cancelled before this block was reached. Retry it to continue.'
      : 'This block is still waiting for a translation run.';
  return (
    <div
      className={cn(
        'rounded-xl border px-3.5 py-3',
        isError ? 'border-danger/25 bg-danger/[0.055]' : 'border-border bg-panel2/45',
      )}
    >
      <div className="flex items-start gap-2.5">
        {isError ? (
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-danger" />
        ) : (
          <CircleSlash className="mt-0.5 h-4 w-4 shrink-0 text-faint" />
        )}
        <div className="min-w-0 flex-1">
          <p className={cn('text-[12px] font-medium', isError ? 'text-danger' : 'text-ink')}>{title}</p>
          <p className="mt-0.5 break-words text-[11.5px] leading-relaxed text-muted">{description}</p>
        </div>
        {canRetry ? (
          <button type="button" className="btn btn-secondary btn-xs shrink-0" onClick={onRetry} title="Translate this block again">
            <RotateCcw className="h-3 w-3" />
            Retry
          </button>
        ) : null}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Main BlockView                                                      */
/* ------------------------------------------------------------------ */
function BlockViewInner({
  index,
  side,
  block,
  marker,
  isHovered,
  isActive,
  editable,
  canRetry,
  targetDir,
  onHover,
  onEditText,
  onEditRows,
  onRetryBlock,
}: BlockViewProps) {
  const output = block as OutputBlock;
  const status = side === 'target' ? output.status : null;
  const showAsPending = side === 'target' && (status === 'pending' || status === 'translating');
  const showAsFailure = side === 'target' && (status === 'error' || status === 'cancelled');
  const targetEditable = side === 'target' && editable && status === 'done' && block.type !== 'code';
  const copyValue =
    block.type === 'table' ? tableRowsText(block) : (block.text || '').replace(/\n+$/g, '');
  const hasContent =
    block.type === 'table' ? Boolean(block.rows && block.rows.length > 0) : Boolean((block.text || '').trim());
  const hasCopy = side === 'source' ? hasContent : (status === 'done' || status === 'kept') && hasContent;

  const handleTextCommit = (next: string) => {
    if (side === 'source') return;
    onEditText(index, next);
  };
  const handleRowsCommit = (rows: string[][]) => {
    if (side === 'source') return;
    onEditRows(index, rows);
  };

  return (
    <div
      data-block-index={index}
      data-block-side={side}
      onMouseEnter={() => onHover(index)}
      onMouseLeave={() => onHover(null)}
      onFocusCapture={() => onHover(index)}
      onBlurCapture={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) onHover(null);
      }}
      className={cn(
        'group relative rounded-xl px-3 py-3 transition-colors duration-150 md:px-4',
        isHovered && 'bg-accent/[0.055]',
        !isHovered && isActive && 'bg-accent/[0.028]',
      )}
    >
      {isHovered ? (
        <span
          className="absolute bottom-3 left-1 top-3 w-[2px] rounded-full bg-accent/65"
          aria-hidden="true"
        />
      ) : null}

      {hasCopy ? (
        <div className="block-copy absolute right-1.5 top-2 z-10 opacity-100 transition-opacity duration-150 md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100">
          <CopyButton
            text={copyValue}
            label={side === 'target' ? 'Copy translated block' : 'Copy original block'}
            successMessage="Block copied"
            iconClassName="h-3.5 w-3.5"
          />
        </div>
      ) : null}

      <div className={cn('block-content min-w-0', hasCopy && 'pr-7')}>
        <BlockMeta block={block} />
        {showAsPending ? (
          <SkeletonBlock block={block} status={status as 'pending' | 'translating'} seed={index} />
        ) : showAsFailure ? (
          <BlockFailure
            status={status as 'error' | 'cancelled'}
            error={output.error}
            canRetry={canRetry}
            onRetry={() => onRetryBlock(index)}
          />
        ) : (
          <BlockContent
            block={block}
            editable={targetEditable}
            marker={marker}
            dir={side === 'target' ? targetDir : 'auto'}
            onEditText={handleTextCommit}
            onEditRows={handleRowsCommit}
          />
        )}
        {side === 'target' && status === 'kept' && block.type === 'code' ? (
          <p className="mt-2 text-[10px] uppercase tracking-[0.14em] text-faint">Kept verbatim · code is never translated</p>
        ) : null}
      </div>
    </div>
  );
}

export const BlockView = memo(BlockViewInner);
