import { BookMarked, FilePlus2, History, KeyRound, X } from 'lucide-react';
import type {
  GlossaryTerm,
  HistoryItem,
  Language,
  ProvidersState,
  SidebarTab,
} from '../types';
import { cn } from '../lib/utils';
import { useFileDrop } from '../lib/fileDrop';
import { GlossaryPanel } from './GlossaryPanel';
import { HistoryPanel } from './HistoryPanel';
import { ProvidersPanel } from './ProvidersPanel';

interface SidebarProps {
  tab: SidebarTab;
  onTabChange: (tab: SidebarTab) => void;
  providers: ProvidersState;
  onProvidersChange: (next: ProvidersState) => void;
  glossary: GlossaryTerm[];
  onGlossaryChange: (next: GlossaryTerm[]) => void;
  history: {
    items: HistoryItem[];
    total: number;
    loading: boolean;
    query: string;
    onQueryChange: (value: string) => void;
    activeId: string | null;
    openingId: string | null;
    onOpen: (id: string) => void;
    onOpenBatch?: (batchId: string) => void;
    onRequestDelete: (item: HistoryItem) => void;
  };
  languages: Language[];
  onNewTranslation: () => void;
  onOpenSetup?: () => void;
  onClose?: () => void;
  onDropFiles?: (files: File[]) => void;
}

const TABS: Array<{ id: SidebarTab; label: string; icon: typeof History }> = [
  { id: 'history', label: 'History', icon: History },
  { id: 'glossary', label: 'Glossary', icon: BookMarked },
  { id: 'providers', label: 'Providers', icon: KeyRound },
];

export function Sidebar({
  tab,
  onTabChange,
  providers,
  onProvidersChange,
  glossary,
  onGlossaryChange,
  history,
  languages,
  onNewTranslation,
  onOpenSetup,
  onClose,
  onDropFiles,
}: SidebarProps) {
  const { active: dropActive, dropProps } = useFileDrop((files) => onDropFiles?.(files));
  return (
    <aside
      className={cn(
        'flex h-full w-[340px] max-w-[92vw] shrink-0 flex-col border-r border-border/75 bg-panel/50 backdrop-blur-xl transition-shadow',
        dropActive && 'ring-2 ring-inset ring-accent/40',
      )}
      {...dropProps}
    >
      {onClose ? (
        <div className="flex items-center justify-between px-4 pt-3">
          <span className="section-label">Library</span>
          <button type="button" className="icon-btn-sm" onClick={onClose} aria-label="Close sidebar">
            <X className="h-4 w-4" />
          </button>
        </div>
      ) : null}
      <div className="shrink-0 px-3 pt-3">
        <button
          type="button"
          onClick={onNewTranslation}
          className="btn btn-secondary btn-xs w-fit"
          title="Start a new translation"
          aria-label="New translation"
        >
          <FilePlus2 className="h-3.5 w-3.5 text-accent" />
          New translation
        </button>
        <div
          role="tablist"
          aria-label="Sidebar sections"
          className="mt-2.5 flex items-center gap-0.5 rounded-xl border border-border/70 bg-panel2/55 p-1"
        >
          {TABS.map((item) => {
            const Icon = item.icon;
            const active = item.id === tab;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => onTabChange(item.id)}
                className={cn('sidebar-tab', active && 'sidebar-tab-active')}
              >
                <Icon className="h-3.5 w-3.5" strokeWidth={active ? 2.2 : 1.8} />
                {item.label}
                {item.id === 'glossary' && glossary.length > 0 ? (
                  <span className="rounded-full bg-accent/15 px-1.5 py-0.5 font-mono text-[9px] text-accent">
                    {glossary.length}
                  </span>
                ) : null}
                {item.id === 'providers' && !providers.providers.find((p) => p.active)?.configured ? (
                  <span className="h-1.5 w-1.5 rounded-full bg-warning" aria-label="Active provider needs a key" />
                ) : null}
              </button>
            );
          })}
        </div>
      </div>
      <div className="min-h-0 flex-1">
        {tab === 'history' ? (
          <HistoryPanel
            items={history.items}
            total={history.total}
            loading={history.loading}
            query={history.query}
            onQueryChange={history.onQueryChange}
            languages={languages}
            activeId={history.activeId}
            openingId={history.openingId}
            onOpen={history.onOpen}
            onOpenBatch={history.onOpenBatch}
            onRequestDelete={history.onRequestDelete}
          />
        ) : null}
        {tab === 'glossary' ? <GlossaryPanel terms={glossary} onChange={onGlossaryChange} /> : null}
        {tab === 'providers' ? (
          <ProvidersPanel state={providers} onChange={onProvidersChange} onOpenSetup={onOpenSetup} />
        ) : null}
      </div>
    </aside>
  );
}
