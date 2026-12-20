import { Clock3, History, Layers, Search, Trash2, X } from 'lucide-react';
import type { HistoryItem, Language } from '../types';
import { cn, formatNumber, languageName, relativeTime } from '../lib/utils';
import { FormatBadge, Spinner, StatusPill } from './ui';

interface HistoryPanelProps {
  items: HistoryItem[];
  total: number;
  loading: boolean;
  query: string;
  onQueryChange: (value: string) => void;
  languages: Language[];
  activeId: string | null;
  openingId: string | null;
  onOpen: (id: string) => void;
  onOpenBatch?: (batchId: string) => void;
  onRequestDelete: (item: HistoryItem) => void;
}

export function HistoryPanel({
  items,
  total,
  loading,
  query,
  onQueryChange,
  languages,
  activeId,
  openingId,
  onOpen,
  onOpenBatch,
  onRequestDelete,
}: HistoryPanelProps) {
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="px-4 pb-3 pt-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-display text-[22px] font-medium leading-none tracking-[-0.01em] text-ink">
            Recent translations
          </h2>
          <span className="chip font-mono">{total}</span>
        </div>
        <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">
          Every finished or partial translation is kept in a local SQLite library on this machine.
        </p>
        <div className="relative mt-3">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-faint" />
          <input
            type="search"
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            placeholder="Search titles and translated text…"
            className="input-sm pl-8 pr-8"
            aria-label="Search translations"
            maxLength={300}
          />
          {loading ? (
            <Spinner className="absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-faint" />
          ) : query ? (
            <button
              type="button"
              onClick={() => onQueryChange('')}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-faint transition-colors hover:bg-panel2 hover:text-ink"
              aria-label="Clear search"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          ) : null}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
        {loading && items.length === 0 ? (
          <div className="flex flex-col gap-2">
            {[0, 1, 2].map((index) => (
              <div key={index} className="card p-3">
                <div className="skeleton h-3 w-24" />
                <div className="skeleton mt-2.5 h-4 w-4/5" />
                <div className="skeleton mt-2 h-3 w-2/3" />
              </div>
            ))}
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border bg-panel/40 px-4 py-8 text-center">
            {query ? (
              <>
                <Search className="mx-auto h-5 w-5 text-faint" />
                <p className="mt-2 text-[12px] font-medium text-ink">No matches</p>
                <p className="mx-auto mt-1 max-w-[220px] text-[11px] leading-relaxed text-muted">
                  Nothing matched “{query.trim()}”. Try a different title, word, or phrase.
                </p>
                <button
                  type="button"
                  className="btn btn-secondary btn-xs mt-3"
                  onClick={() => onQueryChange('')}
                >
                  Clear search
                </button>
              </>
            ) : (
              <>
                <History className="mx-auto h-5 w-5 text-faint" />
                <p className="mt-2 text-[12px] font-medium text-ink">Nothing saved yet</p>
                <p className="mx-auto mt-1 max-w-[240px] text-[11px] leading-relaxed text-muted">
                  Translate your first document and it will appear here, ready to reopen, search, or export.
                </p>
              </>
            )}
          </div>
        ) : (
          <ul className="flex flex-col gap-2">
            {items.map((item, index) => {
              const selected = item.id === activeId;
              const batchId = item.batch_id;
              const showBatch = batchId && onOpenBatch && !items.slice(0, index).some((entry) => entry.batch_id === batchId);
              return (
                <li key={item.id} className="group relative">
                  <button
                    type="button"
                    onClick={() => onOpen(item.id)}
                    disabled={openingId === item.id}
                    aria-current={selected ? 'true' : undefined}
                    className={cn(
                      'block w-full rounded-xl border px-3 py-2.5 pr-8 text-left transition-all duration-150',
                      selected
                        ? 'border-accent/45 bg-panel2 shadow-[0_0_0_1px_rgb(var(--accent)/0.12)]'
                        : 'border-border/80 bg-panel/45 hover:border-border hover:bg-panel/85',
                    )}
                  >
                    <div className="flex items-center gap-2">
                      <FormatBadge format={item.source_format || 'doc'} />
                      <span className="truncate text-[10.5px] text-faint">
                        {languageName(item.source_language, languages)} → {languageName(item.target_language, languages)}
                      </span>
                    </div>
                    <div
                      className={cn(
                        'mt-1.5 line-clamp-2 text-[13px] font-medium leading-snug',
                        selected ? 'text-ink' : 'text-ink/90',
                      )}
                    >
                      {item.title}
                    </div>
                    {item.excerpt_translated ? (
                      <p className="mt-1 line-clamp-2 font-display text-[11.5px] leading-snug text-muted">
                        {item.excerpt_translated}
                      </p>
                    ) : null}
                    <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1">
                      <StatusPill status={item.status} />
                      <span className="inline-flex items-center gap-1 text-[10px] text-faint">
                        <Clock3 className="h-3 w-3" />
                        <span title={item.updated_at}>{relativeTime(item.updated_at)}</span>
                      </span>
                      <span className="text-[10px] text-faint">{formatNumber(item.word_count)} words</span>
                    </div>
                  </button>
                  {showBatch && <button type="button"
                    className="mt-1 flex min-h-8 items-center gap-1.5 px-2 text-[11px] font-medium text-accent hover:underline"
                    disabled={openingId === batchId} onClick={() => onOpenBatch(batchId)}>
                    <Layers className="h-3.5 w-3.5" /> Open document queue
                  </button>}
                  <button
                    type="button"
                    onClick={(event) => {
                      event.stopPropagation();
                      onRequestDelete(item);
                    }}
                    className="absolute right-2 top-2 rounded-md p-1.5 text-faint opacity-60 transition-all duration-150 hover:bg-danger/10 hover:text-danger focus-visible:opacity-100 md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100"
                    aria-label={`Delete translation ${item.title}`}
                    title="Delete translation"
                  >
                    {openingId === item.id ? (
                      <Spinner className="h-3.5 w-3.5" />
                    ) : (
                      <Trash2 className="h-3.5 w-3.5" />
                    )}
                  </button>
                </li>
              );
            })}
            {loading ? (
              <li className="flex items-center justify-center gap-2 py-3 text-[11px] text-faint">
                <Spinner className="h-3.5 w-3.5" />
                Updating library…
              </li>
            ) : null}
          </ul>
        )}
      </div>
    </div>
  );
}
