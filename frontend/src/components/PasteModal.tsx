import { useEffect, useRef, useState } from 'react';
import { ClipboardPaste, FileText } from 'lucide-react';
import { Modal, Spinner } from './ui';
import { cn, formatNumber } from '../lib/utils';

interface PasteModalProps {
  open: boolean;
  onClose: () => void;
  onParse: (text: string, hint: 'auto' | 'txt' | 'md') => Promise<boolean>;
  busy: boolean;
}

const HINTS: Array<{ value: 'auto' | 'txt' | 'md'; label: string }> = [
  { value: 'auto', label: 'Auto' },
  { value: 'txt', label: 'Plain text' },
  { value: 'md', label: 'Markdown' },
];

export function PasteModal({ open, onClose, onParse, busy }: PasteModalProps) {
  const [text, setText] = useState('');
  const [hint, setHint] = useState<'auto' | 'txt' | 'md'>('auto');
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!open) return;
    setText('');
    setHint('auto');
    const timer = window.setTimeout(() => textareaRef.current?.focus(), 80);
    return () => window.clearTimeout(timer);
  }, [open]);

  async function handleParse() {
    if (!text.trim() || busy) return;
    const success = await onParse(text, hint);
    if (success) {
      setText('');
      setHint('auto');
    }
  }

  const canParse = text.trim().length > 0 && !busy;

  return (
    <Modal
      open={open}
      onClose={busy ? () => undefined : onClose}
      title="Paste text to translate"
      description="Paste an article, notes, a transcript, or a localization string. Structure is detected automatically."
      widthClass="max-w-2xl"
      bodyClass="px-5 py-4"
      footer={
        <>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="button" className="btn btn-primary btn-sm" onClick={handleParse} disabled={!canParse}>
            {busy ? <Spinner className="h-3.5 w-3.5" /> : <FileText className="h-3.5 w-3.5" />}
            Parse text
          </button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <div className="relative">
          <textarea
            ref={textareaRef}
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
                event.preventDefault();
                void handleParse();
              }
            }}
            placeholder={
              'Paste or type your text here…\n\nMarkdown headings, lists, tables, and fenced code blocks are preserved automatically.'
            }
            className="input min-h-[280px] resize-y font-display text-[15px] leading-relaxed md:min-h-[320px]"
            spellCheck={false}
            aria-label="Text to parse"
          />
          <ClipboardPaste className="pointer-events-none absolute right-3 top-3 h-4 w-4 text-faint" />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="section-label">Force format</span>
            <div className="flex rounded-lg border border-border bg-panel2 p-0.5">
              {HINTS.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  onClick={() => setHint(item.value)}
                  className={cn(
                    'rounded-md px-2.5 py-1 text-[11.5px] font-medium transition-colors',
                    hint === item.value ? 'bg-panel text-ink shadow-sm' : 'text-muted hover:text-ink',
                  )}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
          <span className="font-mono text-[10.5px] text-faint">
            {formatNumber(text.length)} chars · {formatNumber(text.trim() ? text.trim().split(/\s+/).length : 0)} words
          </span>
        </div>
        <p className="text-[11px] leading-relaxed text-faint">
          Auto lets Glossaria detect Markdown-style headings, lists, tables, and fenced code. Press{' '}
          <kbd className="rounded border border-border bg-panel2 px-1 py-0.5 font-mono text-[10px]">⌘/Ctrl</kbd> +{' '}
          <kbd className="rounded border border-border bg-panel2 px-1 py-0.5 font-mono text-[10px]">Enter</kbd> to parse.
        </p>
      </div>
    </Modal>
  );
}
