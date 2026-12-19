import { useState } from 'react';
import { BookMarked, Plus, ShieldOff, Trash2 } from 'lucide-react';
import type { GlossaryTerm } from '../types';
import { Toggle } from './ui';
import { useToast } from './Toasts';

interface GlossaryPanelProps {
  terms: GlossaryTerm[];
  onChange: (next: GlossaryTerm[]) => void;
}

export function GlossaryPanel({ terms, onChange }: GlossaryPanelProps) {
  const { toast } = useToast();
  const [source, setSource] = useState('');
  const [target, setTarget] = useState('');
  const [keep, setKeep] = useState(false);

  const canAdd = source.trim().length > 0 && (keep || target.trim().length > 0);

  function addTerm() {
    if (!canAdd) return;
    const cleanSource = source.trim();
    const cleanTarget = keep ? '' : target.trim();
    if (terms.some((term) => term.source.toLowerCase() === cleanSource.toLowerCase())) {
      toast({
        kind: 'warning',
        title: 'That source term is already in the glossary',
        description: 'Remove the existing entry first if you want to change its rendering.',
      });
      return;
    }
    onChange([...terms, { source: cleanSource, target: cleanTarget, do_not_translate: keep }]);
    setSource('');
    setTarget('');
    setKeep(false);
  }

  function removeTerm(index: number) {
    onChange(terms.filter((_, current) => current !== index));
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="px-4 pb-3 pt-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-display text-[22px] font-medium leading-none tracking-[-0.01em] text-ink">Glossary</h2>
          <span className="chip font-mono">{terms.length}</span>
        </div>
        <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">
          Enforce a name, product term, or phrase consistently across every block of the next translation.
        </p>
      </div>

      <div className="px-4">
        <div className="card p-3.5">
          <div className="flex flex-col gap-2">
            <div>
              <label htmlFor="glossary-source" className="section-label mb-1.5 block">
                Source term
              </label>
              <input
                id="glossary-source"
                className="input-sm"
                value={source}
                onChange={(event) => setSource(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') addTerm();
                }}
                placeholder="e.g. source text"
                maxLength={300}
              />
            </div>
            <div>
              <label htmlFor="glossary-target" className="section-label mb-1.5 block">
                Translation
              </label>
              <input
                id="glossary-target"
                className="input-sm"
                value={target}
                onChange={(event) => setTarget(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') addTerm();
                }}
                placeholder={keep ? 'Kept exactly as written' : 'e.g. texto original'}
                disabled={keep}
                maxLength={300}
              />
            </div>
            <div className="flex items-center justify-between gap-3 pt-0.5">
              <span className="inline-flex items-center gap-1.5 text-[11.5px] text-muted">
                <ShieldOff className="h-3.5 w-3.5 text-faint" />
                Do not translate
              </span>
              <Toggle checked={keep} onChange={setKeep} label="Do not translate this term" />
            </div>
            <button type="button" className="btn btn-secondary btn-sm mt-1 w-full" onClick={addTerm} disabled={!canAdd}>
              <Plus className="h-3.5 w-3.5" />
              Add term
            </button>
          </div>
        </div>
      </div>

      <div className="mt-4 min-h-0 flex-1 overflow-y-auto px-4 pb-6">
        <div className="mb-2 flex items-center justify-between">
          <span className="section-label">Active terms</span>
          {terms.length > 0 ? (
            <button
              type="button"
              className="text-[10.5px] font-medium text-faint transition-colors hover:text-danger"
              onClick={() => {
                onChange([]);
                toast({ kind: 'info', title: 'Glossary cleared' });
              }}
            >
              Clear all
            </button>
          ) : null}
        </div>
        {terms.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border bg-panel/40 px-4 py-7 text-center">
            <BookMarked className="mx-auto h-5 w-5 text-faint" />
            <p className="mt-2 text-[12px] font-medium text-ink">No terms yet</p>
            <p className="mx-auto mt-1 max-w-[220px] text-[11px] leading-relaxed text-muted">
              Add a term pair to lock in terminology, or mark a word to stay exactly as written.
            </p>
          </div>
        ) : (
          <ul className="flex flex-col gap-1.5">
            {terms.map((term, index) => (
              <li
                key={`${term.source}-${index}`}
                className="group flex items-start gap-2 rounded-xl border border-border/80 bg-panel/55 px-3 py-2.5 transition-colors hover:border-border hover:bg-panel"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[12.5px] leading-snug">
                    <span className="break-words font-medium text-ink">{term.source}</span>
                    <span className="text-faint">→</span>
                    {term.do_not_translate ? (
                      <span className="inline-flex items-center gap-1 rounded-md border border-warning/25 bg-warning/10 px-1.5 py-0.5 text-[10px] font-medium text-warning">
                        <ShieldOff className="h-3 w-3" />
                        keep unchanged
                      </span>
                    ) : (
                      <span className="break-words text-accent">{term.target}</span>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => removeTerm(index)}
                  className="icon-btn-sm -mr-1 -mt-1 text-faint hover:text-danger"
                  aria-label={`Remove glossary term ${term.source}`}
                  title="Remove term"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-4 text-[10.5px] leading-relaxed text-faint">
          The glossary is saved in this browser and sent with each translation request. Terms apply to every
          block and every page.
        </p>
      </div>
    </div>
  );
}
