import { useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  BookMarked,
  ChevronDown,
  CircleSlash,
  FilePlus2,
  Languages,
  RotateCcw,
  Sparkles,
} from 'lucide-react';
import type { JobStatus, Language, Prefs, StyleOption } from '../types';
import { cn } from '../lib/utils';
import { useFileDrop } from '../lib/fileDrop';
import { Select, Spinner } from './ui';

interface MobileWorkspaceHeaderProps {
  title: string;
  meta: string;
  warnings: string[];
  languageSummary: string;
  languageSummaryLabel: string;
  settingsOpen: boolean;
  onToggleSettings: () => void;
  onNewTranslation: () => void;
  prefs: Prefs;
  languages: Language[];
  styles: StyleOption[];
  onPrefsChange: (next: Prefs) => void;
  glossaryCount: number;
  onOpenGlossary: () => void;
  jobId: string | null;
  jobStatus: JobStatus;
  starting: boolean;
  cancelling: boolean;
  retrying: boolean;
  allDone: boolean;
  translateDisabled: boolean;
  translateTitle: string;
  onTranslate: () => void;
  onCancel: () => void;
  onRetryAll: () => void;
  onDropFiles?: (files: File[]) => void;
}

function MobileWarningsPill({ warnings }: { warnings: string[] }) {
  const [open, setOpen] = useState(false);
  if (!warnings.length) return null;
  return (
    <div className="px-3 pb-1.5">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex min-h-8 w-full items-center gap-2 rounded-full border border-warning/25 bg-warning/[0.07] px-3 py-1 text-left transition-colors hover:bg-warning/[0.12]"
        data-testid="mobile-warnings-toggle"
      >
        <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-warning" />
        <span className="min-w-0 flex-1 truncate text-[10.5px] font-medium text-warning">
          {warnings.length} parsing note{warnings.length === 1 ? '' : 's'} · {warnings[0]}
        </span>
        <ChevronDown
          className={cn('h-3.5 w-3.5 shrink-0 text-warning/75 transition-transform', open && 'rotate-180')}
        />
      </button>
      {open ? (
        <ul
          className="mt-1.5 max-h-40 space-y-1.5 overflow-y-auto rounded-xl border border-warning/20 bg-panel/85 p-2.5"
          data-testid="mobile-warnings-list"
        >
          {warnings.map((warning, index) => (
            <li key={`${warning}-${index}`} className="break-words text-[11px] leading-relaxed text-warning/90">
              {warning}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function MobileWorkspaceHeader({
  title,
  meta,
  warnings,
  languageSummary,
  languageSummaryLabel,
  settingsOpen,
  onToggleSettings,
  onNewTranslation,
  prefs,
  languages,
  styles,
  onPrefsChange,
  glossaryCount,
  onOpenGlossary,
  jobId,
  jobStatus,
  starting,
  cancelling,
  retrying,
  allDone,
  translateDisabled,
  translateTitle,
  onTranslate,
  onCancel,
  onRetryAll,
  onDropFiles,
}: MobileWorkspaceHeaderProps) {
  const running = jobStatus === 'running';
  const { active: dropActive, dropProps } = useFileDrop((files) => onDropFiles?.(files));
  return (
    <div
      className={cn(
        'relative z-20 shrink-0 border-b border-border/70 bg-panel/35 transition-shadow md:hidden',
        dropActive && 'ring-2 ring-inset ring-accent/40',
      )}
      data-testid="mobile-workspace-header"
      {...dropProps}
    >
      <div className="flex min-h-11 items-center gap-1.5 px-3">
        <div className="min-w-0 flex-1">
          <p className="truncate font-display text-[16px] font-medium leading-tight tracking-[-0.01em] text-ink" title={title}>
            {title}
          </p>
          <p className="mt-0.5 truncate text-[9.5px] leading-none text-faint">{meta}</p>
        </div>
        <button
          type="button"
          onClick={onToggleSettings}
          aria-expanded={settingsOpen}
          aria-controls="mobile-workspace-settings"
          aria-label={`Translation settings: ${languageSummaryLabel}`}
          className={cn(
            'inline-flex min-h-11 min-w-0 max-w-[40%] shrink-0 items-center gap-1 rounded-xl border px-2 text-[10.5px] font-medium transition-colors',
            settingsOpen
              ? 'border-accent/50 bg-accent/10 text-accent'
              : 'border-border bg-panel/70 text-ink hover:border-accent/40',
          )}
          data-testid="mobile-settings-toggle"
        >
          <Languages className="h-3.5 w-3.5 shrink-0" />
          <span className="min-w-0 truncate">{languageSummary}</span>
          <ChevronDown
            className={cn('h-3.5 w-3.5 shrink-0 transition-transform', settingsOpen && 'rotate-180')}
          />
        </button>
        <button
          type="button"
          onClick={onNewTranslation}
          className="btn btn-secondary btn-sm min-h-11 shrink-0 px-2.5"
          aria-label="New translation"
          title="Start a new translation"
          data-testid="mobile-new-translation"
        >
          <FilePlus2 className="h-3.5 w-3.5" />
          New
        </button>
      </div>
      <MobileWarningsPill warnings={warnings} />
      {settingsOpen ? (
        <div
          id="mobile-workspace-settings"
          data-testid="mobile-settings-panel"
          className="absolute inset-x-0 top-full max-h-[55dvh] overflow-y-auto border-b border-border bg-panel px-3 py-3 shadow-lift"
        >
          <div className="grid gap-2.5">
            <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
              <Select
                aria-label="Source language"
                value={prefs.sourceLanguage}
                onChange={(event) => onPrefsChange({ ...prefs, sourceLanguage: event.target.value })}
                disabled={running || starting}
                wrapperClassName="min-w-0"
                className="min-h-11 py-2 pl-2.5 pr-7 text-[12px]"
              >
                <option value="auto">Auto-detect</option>
                {languages.map((language) => (
                  <option key={language.code} value={language.code}>
                    {language.name}
                  </option>
                ))}
              </Select>
              <ArrowRight className="h-4 w-4 shrink-0 text-faint" aria-hidden="true" />
              <Select
                aria-label="Target language"
                value={prefs.targetLanguage}
                onChange={(event) => onPrefsChange({ ...prefs, targetLanguage: event.target.value })}
                disabled={running || starting}
                wrapperClassName="min-w-0"
                className="min-h-11 py-2 pl-2.5 pr-7 text-[12px]"
              >
                {languages.map((language) => (
                  <option key={language.code} value={language.code}>
                    {language.name}
                  </option>
                ))}
              </Select>
            </div>
            <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-2">
              <Select
                aria-label="Translation style"
                title={styles.find((style) => style.id === prefs.style)?.description}
                value={prefs.style}
                onChange={(event) => onPrefsChange({ ...prefs, style: event.target.value })}
                disabled={running || starting}
                wrapperClassName="min-w-0"
                className="min-h-11 py-2 pl-3 pr-8 text-[12px]"
              >
                {styles.map((style) => (
                  <option key={style.id} value={style.id}>
                    {style.name}
                  </option>
                ))}
              </Select>
              <button
                type="button"
                className="btn btn-secondary btn-sm min-h-11 shrink-0"
                onClick={onOpenGlossary}
                title="Manage glossary terms"
              >
                <BookMarked className="h-3.5 w-3.5" />
                Glossary
                {glossaryCount > 0 ? (
                  <span className="rounded-full bg-accent/15 px-1.5 py-0.5 font-mono text-[9px] text-accent">
                    {glossaryCount}
                  </span>
                ) : null}
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {running ? (
                <button
                  type="button"
                  className="btn btn-danger btn-sm min-h-11 flex-1"
                  onClick={onCancel}
                  disabled={cancelling}
                >
                  {cancelling ? <Spinner className="h-3.5 w-3.5" /> : <CircleSlash className="h-3.5 w-3.5" />}
                  Cancel
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-primary btn-sm min-h-11 flex-1"
                  onClick={onTranslate}
                  disabled={translateDisabled}
                  title={translateTitle}
                >
                  {starting ? <Spinner className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
                  {jobId ? 'Translate again' : 'Translate'}
                </button>
              )}
              {!running && jobId && !allDone ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm min-h-11"
                  onClick={onRetryAll}
                  disabled={retrying}
                >
                  {retrying ? <Spinner className="h-3.5 w-3.5" /> : <RotateCcw className="h-3.5 w-3.5" />}
                  Retry unfinished
                </button>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
