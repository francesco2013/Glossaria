import type { JobStatus, OutputBlock, ParsedDocument } from '../types';

export interface NewTranslationProgress {
  runId: number;
  chunkIndex: number;
  chunkCount: number;
  activeIndices: number[];
  translatedWords?: number;
  totalTranslatableWords?: number;
  progressPercent?: number | null;
}

export interface NewTranslationReset {
  doc: ParsedDocument | null;
  outputBlocks: OutputBlock[];
  jobId: string | null;
  jobStatus: JobStatus;
  jobError: string | null;
  outputTargetLanguage: string | null;
  progress: NewTranslationProgress;
  backgroundJobId: string | null;
}

/**
 * Reset the active editor state for a brand-new translation.
 *
 * The caller intentionally leaves the history list untouched. A running job
 * is reported through `backgroundJobId` so the UI can keep the server-side
 * translation alive and tell the user where to reopen it.
 */
export function newTranslationSession(
  previousJobId: string | null,
  previousStatus: JobStatus,
): NewTranslationReset {
  return {
    doc: null,
    outputBlocks: [],
    jobId: null,
    jobStatus: 'idle',
    jobError: null,
    outputTargetLanguage: null,
    progress: { runId: 0, chunkIndex: 0, chunkCount: 0, activeIndices: [], translatedWords: 0, totalTranslatableWords: 0, progressPercent: null },
    backgroundJobId: previousStatus === 'running' ? previousJobId : null,
  };
}
