import {
  useEffect,
  useRef,
  useState,
} from 'react';
import type { ButtonHTMLAttributes, ReactNode, SelectHTMLAttributes } from 'react';
import { Check, ChevronDown, Copy, Loader2, X } from 'lucide-react';
import type { JobStatus } from '../types';
import { cn, copyText } from '../lib/utils';
import { useToast } from './Toasts';

/* ------------------------------------------------------------------ */
/* Spinner                                                             */
/* ------------------------------------------------------------------ */
export function Spinner({ className = 'h-4 w-4' }: { className?: string }) {
  return <Loader2 className={cn('animate-spin', className)} strokeWidth={2.2} aria-hidden="true" />;
}

/* ------------------------------------------------------------------ */
/* Modal                                                               */
/* ------------------------------------------------------------------ */
interface ModalProps {
  open: boolean;
  onClose: () => void;
  title?: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  widthClass?: string;
  bodyClass?: string;
  closeOnBackdrop?: boolean;
}

export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  widthClass = 'max-w-lg',
  bodyClass = 'px-5 py-4',
  closeOnBackdrop = true,
}: ModalProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        onCloseRef.current();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    const previous = document.activeElement as HTMLElement | null;
    window.setTimeout(() => panelRef.current?.focus(), 20);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      previous?.focus?.();
    };
  }, [open]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm animate-fade-in"
      onMouseDown={(event) => {
        if (closeOnBackdrop && event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        className={cn(
          'flex max-h-[90vh] w-full flex-col overflow-hidden rounded-2xl border border-border bg-panel shadow-lift outline-none animate-slide-up',
          widthClass,
        )}
      >
        {title ? (
          <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
            <div className="min-w-0">
              <h2 className="font-display text-[22px] font-medium leading-tight tracking-[-0.01em] text-ink">
                {title}
              </h2>
              {description ? <p className="mt-1 text-[12.5px] leading-relaxed text-muted">{description}</p> : null}
            </div>
            <button type="button" className="icon-btn -mr-1 -mt-1" onClick={onClose} aria-label="Close dialog">
              <X className="h-4 w-4" />
            </button>
          </div>
        ) : null}
        <div className={cn('min-h-0 flex-1 overflow-y-auto', bodyClass)}>{children}</div>
        {footer ? (
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border px-5 py-3.5">{footer}</div>
        ) : null}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* ConfirmDialog                                                       */
/* ------------------------------------------------------------------ */
interface ConfirmDialogProps {
  open: boolean;
  title: string;
  description: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  danger = false,
  busy = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  return (
    <Modal
      open={open}
      onClose={busy ? () => undefined : onCancel}
      title={title}
      widthClass="max-w-md"
      footer={
        <>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onCancel} disabled={busy}>
            {cancelLabel}
          </button>
          <button
            type="button"
            className={cn('btn btn-sm', danger ? 'btn-danger' : 'btn-primary')}
            onClick={onConfirm}
            disabled={busy}
          >
            {busy ? <Spinner className="h-3.5 w-3.5" /> : null}
            {confirmLabel}
          </button>
        </>
      }
    >
      <div className="text-[13px] leading-relaxed text-muted">{description}</div>
    </Modal>
  );
}

/* ------------------------------------------------------------------ */
/* Select                                                              */
/* ------------------------------------------------------------------ */
interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  wrapperClassName?: string;
  children: ReactNode;
}

export function Select({ wrapperClassName, className, children, ...rest }: SelectProps) {
  return (
    <div className={cn('relative', wrapperClassName)}>
      <select {...rest} className={cn('select-input', className)}>
        {children}
      </select>
      <ChevronDown
        className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-faint"
        aria-hidden="true"
      />
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Toggle                                                              */
/* ------------------------------------------------------------------ */
export function Toggle({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors duration-150 disabled:opacity-40',
        checked ? 'border-accent/70 bg-accent/80' : 'border-border bg-panel3',
      )}
    >
      <span
        className={cn(
          'absolute top-1/2 h-3.5 w-3.5 -translate-y-1/2 rounded-full bg-panel shadow-sm transition-all duration-150',
          checked ? 'left-[18px] bg-accentink' : 'left-[2px]',
        )}
      />
    </button>
  );
}

/* ------------------------------------------------------------------ */
/* CopyButton                                                          */
/* ------------------------------------------------------------------ */
interface CopyButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onClick'> {
  text: string;
  iconOnly?: boolean;
  label?: string;
  successMessage?: string;
  iconClassName?: string;
}

export function CopyButton({
  text,
  iconOnly = true,
  label = 'Copy',
  successMessage = 'Copied to clipboard',
  className,
  iconClassName = 'h-3.5 w-3.5',
  ...rest
}: CopyButtonProps) {
  const { toast } = useToast();
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (timer.current) window.clearTimeout(timer.current);
    },
    [],
  );

  async function handleCopy() {
    const ok = await copyText(text);
    if (!ok) {
      toast({ kind: 'error', title: 'Copy failed', description: 'Your browser blocked clipboard access.' });
      return;
    }
    setCopied(true);
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCopied(false), 1600);
    if (!iconOnly) toast({ kind: 'success', title: successMessage });
  }

  return (
    <button
      type="button"
      {...rest}
      onClick={handleCopy}
      aria-label={rest['aria-label'] || label}
      title={rest.title || label}
      className={cn(
        iconOnly ? 'icon-btn-sm' : 'btn btn-secondary btn-sm',
        className,
      )}
    >
      {copied ? (
        <Check className={cn(iconClassName, 'text-success')} strokeWidth={2.2} />
      ) : (
        <Copy className={iconClassName} strokeWidth={1.9} />
      )}
      {!iconOnly ? <span>{copied ? 'Copied' : label}</span> : null}
    </button>
  );
}

/* ------------------------------------------------------------------ */
/* Status bits                                                         */
/* ------------------------------------------------------------------ */
const JOB_STATUS_META: Record<string, { label: string; dot: string; text: string; bg: string }> = {
  running: { label: 'Translating', dot: 'bg-accent animate-pulse', text: 'text-accent', bg: 'bg-accent/10 border-accent/25' },
  completed: { label: 'Complete', dot: 'bg-success', text: 'text-success', bg: 'bg-success/10 border-success/25' },
  partial: { label: 'Needs retry', dot: 'bg-warning', text: 'text-warning', bg: 'bg-warning/10 border-warning/25' },
  cancelled: { label: 'Cancelled', dot: 'bg-faint', text: 'text-muted', bg: 'bg-panel2 border-border' },
  error: { label: 'Failed', dot: 'bg-danger', text: 'text-danger', bg: 'bg-danger/10 border-danger/25' },
  idle: { label: 'Ready', dot: 'bg-faint', text: 'text-muted', bg: 'bg-panel2 border-border' },
};

export function jobStatusLabel(status: string): string {
  return JOB_STATUS_META[status]?.label || status;
}

export function StatusPill({ status, className }: { status: JobStatus | string; className?: string }) {
  const meta = JOB_STATUS_META[status] || JOB_STATUS_META.idle;
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10.5px] font-medium leading-none',
        meta.bg,
        meta.text,
        className,
      )}
    >
      <span className={cn('h-1.5 w-1.5 rounded-full', meta.dot)} aria-hidden="true" />
      {meta.label}
    </span>
  );
}

export function FormatBadge({ format, className }: { format: string; className?: string }) {
  const label = (format || 'doc').toUpperCase().slice(0, 6);
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-md border border-accent/25 bg-accent/10 px-1.5 py-0.5 font-mono text-[9.5px] font-semibold uppercase tracking-[0.08em] text-accent',
        className,
      )}
    >
      {label}
    </span>
  );
}
