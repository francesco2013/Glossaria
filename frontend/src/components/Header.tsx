import { ChevronDown, Languages, Moon, PanelLeft, Sun } from 'lucide-react';
import type { ProvidersState } from '../types';
import type { Theme } from '../lib/storage';
import { keyOriginMeta } from '../lib/keyOrigin';
import { cn } from '../lib/utils';
import { useFileDrop } from '../lib/fileDrop';

interface HeaderProps {
  providers: ProvidersState | null;
  theme: Theme;
  onToggleTheme: () => void;
  onToggleSidebar: () => void;
  onOpenProviders: () => void;
  onNewTranslation: () => void;
  onDropFiles?: (files: File[]) => void;
}

export function BrandMark({ className = 'h-9 w-9' }: { className?: string }) {
  return (
    <span
      className={cn(
        'relative inline-flex shrink-0 items-center justify-center rounded-[11px] bg-gradient-to-br from-[#ecd29a] via-[#d3af6d] to-[#a97f3e] text-[#1b160e] shadow-[0_1px_0_rgb(255_255_255/0.35)_inset,0_10px_24px_-12px_rgb(var(--accent)/0.8)]',
        className,
      )}
      aria-hidden="true"
    >
      <Languages className="h-[52%] w-[52%]" strokeWidth={2.3} />
    </span>
  );
}

export function Header({
  providers,
  theme,
  onToggleTheme,
  onToggleSidebar,
  onOpenProviders,
  onNewTranslation,
  onDropFiles,
}: HeaderProps) {
  const active = providers?.providers.find((provider) => provider.active) || null;
  const configured = active ? active.configured : true;
  const { active: dropActive, dropProps } = useFileDrop((files) => onDropFiles?.(files));

  return (
    <header
      className={cn(
        'relative z-30 flex h-14 shrink-0 items-center gap-1.5 border-b border-border/75 bg-canvas/80 px-3 backdrop-blur-xl transition-shadow md:h-16 md:px-5',
        dropActive && 'ring-2 ring-inset ring-accent/40',
      )}
      {...dropProps}
    >
      <button
        type="button"
        className="icon-btn shrink-0 lg:hidden"
        onClick={onToggleSidebar}
        aria-label="Open sidebar"
        title="History, glossary, and providers"
      >
        <PanelLeft className="h-[17px] w-[17px]" />
      </button>

      <button
        type="button"
        onClick={onNewTranslation}
        className="group -ml-2 flex min-w-0 items-center gap-2.5 rounded-xl px-2 py-1.5 text-left transition-colors hover:bg-panel2/65 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
        aria-label="New translation — return to the upload screen"
        title="New translation"
      >
        <BrandMark />
        <div className="min-w-0">
          <div className="font-display truncate text-[19px] font-medium leading-none tracking-[-0.015em] text-ink transition-colors group-hover:text-accent md:text-[25px]">
            Glossaria
          </div>
          <div className="mt-1 hidden text-[9px] font-semibold uppercase tracking-[0.24em] text-faint md:block">
            Local document atelier
          </div>
        </div>
      </button>

      <div className="ml-auto flex min-w-0 items-center gap-1">
        <button
          type="button"
          onClick={onOpenProviders}
          className="group flex min-w-0 items-center gap-2 rounded-full border border-border bg-panel/70 py-1.5 pl-2.5 pr-2 text-left transition-colors hover:border-accent/40 hover:bg-panel2"
          title="Open provider settings"
          aria-label="Active translation provider. Open provider settings."
        >
          <span
            className={cn(
              'h-1.5 w-1.5 shrink-0 rounded-full',
              !configured ? 'bg-warning' : keyOriginMeta(active?.key_origin).dotClass,
            )}
            aria-hidden="true"
          />
          <span className="hidden text-[9.5px] font-semibold uppercase tracking-[0.16em] text-faint sm:inline">
            Provider
          </span>
          <span className="max-w-[80px] min-w-0 truncate text-[12px] font-medium text-ink md:max-w-none">
            {active ? active.name : 'Loading'}
          </span>
          <span className="hidden max-w-[150px] truncate font-mono text-[10px] text-faint lg:inline">
            {active ? active.model : ''}
          </span>
          {active && !configured ? (
            <span className="hidden sm:inline rounded-full bg-warning/10 px-1.5 py-0.5 text-[9.5px] font-medium text-warning">
              key needed
            </span>
          ) : null}
          <ChevronDown className="h-3 w-3 shrink-0 text-faint transition-transform group-hover:translate-y-px" />
        </button>

        <button
          type="button"
          className="icon-btn shrink-0"
          onClick={onToggleTheme}
          aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
        >
          {theme === 'dark' ? <Sun className="h-[17px] w-[17px]" /> : <Moon className="h-[17px] w-[17px]" />}
        </button>
      </div>
    </header>
  );
}
