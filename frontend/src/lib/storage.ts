import type { GlossaryTerm, Prefs } from '../types';
import { PREF_DEFAULTS } from './api';

const THEME_KEY = 'glossaria:theme';
const GLOSSARY_KEY = 'glossaria:glossary';
const PREFS_KEY = 'glossaria:prefs';
const ACTIVE_BATCH_KEY = 'glossaria:active-batch';
const ACTIVE_JOB_KEY = 'glossaria:active-job';

export type Theme = 'dark' | 'light';

export function readStoredTheme(): Theme {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return value === 'light' ? 'light' : 'dark';
  } catch {
    return 'dark';
  }
}

export function storeTheme(theme: Theme): void {
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // storage may be unavailable in private mode; the theme still applies for this session
  }
}

export function loadGlossary(): GlossaryTerm[] {
  try {
    const raw = localStorage.getItem(GLOSSARY_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object')
      .map((item) => ({
        source: typeof item.source === 'string' ? item.source : '',
        target: typeof item.target === 'string' ? item.target : '',
        do_not_translate: Boolean(item.do_not_translate),
      }))
      .filter((item) => item.source.trim() !== '');
  } catch {
    return [];
  }
}

export function saveGlossary(terms: GlossaryTerm[]): void {
  try {
    localStorage.setItem(GLOSSARY_KEY, JSON.stringify(terms));
  } catch {
    // ignore quota / storage errors
  }
}

export function loadPrefs(languages: Array<{ code: string }> | null): Prefs {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    const parsed = raw ? (JSON.parse(raw) as Partial<Prefs>) : {};
    const validCodes = new Set((languages || []).map((language) => language.code));
    const target =
      typeof parsed.targetLanguage === 'string' && (!validCodes.size || validCodes.has(parsed.targetLanguage))
        ? parsed.targetLanguage
        : PREF_DEFAULTS.targetLanguage;
    const source =
      parsed.sourceLanguage === 'auto' ||
      (typeof parsed.sourceLanguage === 'string' && (!validCodes.size || validCodes.has(parsed.sourceLanguage)))
        ? parsed.sourceLanguage || 'auto'
        : PREF_DEFAULTS.sourceLanguage;
    const style = ['natural', 'formal', 'technical', 'literary', 'concise'].includes(parsed.style || '')
      ? (parsed.style as string)
      : PREF_DEFAULTS.style;
    return { sourceLanguage: source, targetLanguage: target, style };
  } catch {
    return { ...PREF_DEFAULTS, targetLanguage: languages?.some((l) => l.code === 'es') ? 'es' : languages?.[0]?.code || 'es' };
  }
}

export function savePrefs(prefs: Prefs): void {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // ignore
  }
}

export function loadActiveBatchId(): string | null {
  try {
    return localStorage.getItem(ACTIVE_BATCH_KEY) || null;
  } catch {
    return null;
  }
}

export function saveActiveBatchId(batchId: string): void {
  try {
    localStorage.setItem(ACTIVE_BATCH_KEY, batchId);
  } catch {
    // ignore quota / storage errors
  }
}

export function clearActiveBatchId(): void {
  try {
    localStorage.removeItem(ACTIVE_BATCH_KEY);
  } catch {
    // ignore
  }
}

export function loadActiveJobId(): string | null {
  try {
    return localStorage.getItem(ACTIVE_JOB_KEY) || null;
  } catch {
    return null;
  }
}

export function saveActiveJobId(jobId: string | null): void {
  try {
    if (jobId) localStorage.setItem(ACTIVE_JOB_KEY, jobId);
    else localStorage.removeItem(ACTIVE_JOB_KEY);
  } catch {
    // Storage may be disabled.
  }
}
