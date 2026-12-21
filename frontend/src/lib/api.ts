import type {
  BatchSummary,
  Catalog,
  ExportFormat,
  FormatsCatalog,
  HistoryListResponse,
  HistoryRecord,
  JobSummary,
  Language,
  ModelListResponse,
  OutputBlock,
  ParseProgress,
  ParseProgressStage,
  ParsedDocument,
  Prefs,
  ProvidersState,
  SetupState,
  StyleOption,
  TestProviderResponse,
  TranslationSettings,
} from '../types';

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

function detailToMessage(detail: unknown, fallback: string): string {
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (item && typeof item === 'object') {
          const record = item as Record<string, unknown>;
          if (typeof record.message === 'string') return record.message;
          if (typeof record.msg === 'string') {
            const loc = typeof record.loc === 'string' ? record.loc : '';
            return loc ? `${loc}: ${record.msg}` : record.msg;
          }
        }
        return typeof item === 'string' ? item : '';
      })
      .filter(Boolean);
    if (parts.length) return parts.join('; ');
  }
  if (detail && typeof detail === 'object') {
    const record = detail as Record<string, unknown>;
    if (typeof record.message === 'string') return record.message;
    if (typeof record.detail === 'string') return record.detail;
  }
  return fallback;
}

async function errorFromResponse(response: Response): Promise<ApiError> {
  let detail: unknown = undefined;
  let message = '';
  try {
    const contentType = response.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
      const payload = await response.json();
      if (payload && typeof payload === 'object') {
        const record = payload as Record<string, unknown>;
        detail = record.detail;
        if (typeof record.message === 'string') message = record.message;
      }
    } else {
      const text = await response.text();
      if (text && text.length < 500) message = text;
    }
  } catch {
    // ignore malformed error payloads
  }
  if (!message) {
    message = detailToMessage(detail, response.statusText || `Request failed (${response.status})`);
  }
  return new ApiError(message, response.status, detail);
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError('Could not reach the Glossaria backend. Is the server running?', 0);
  }
  if (!response.ok) throw await errorFromResponse(response);
  return (await response.json()) as T;
}

function jsonInit(method: string, payload: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  };
}

export const api = {
  async getProviders(): Promise<ProvidersState> {
    return requestJson<ProvidersState>('api/providers');
  },

  async getSetup(): Promise<SetupState> {
    return requestJson<SetupState>('api/setup');
  },

  async completeSetup(): Promise<SetupState> {
    return requestJson<SetupState>('api/setup/complete', { method: 'POST' });
  },

  async getCatalog(): Promise<Catalog> {
    const [languagesResponse, formatsResponse] = await Promise.all([
      requestJson<{ languages: Language[]; styles: StyleOption[] }>('api/languages'),
      requestJson<FormatsCatalog>('api/formats'),
    ]);
    return {
      languages: languagesResponse.languages,
      styles: languagesResponse.styles,
      inputFormats: formatsResponse.input,
      exportFormats: formatsResponse.exports,
      defaults: formatsResponse.defaults,
    };
  },

  async updateProvider(
    providerId: string,
    payload: { base_url?: string; model?: string; api_key?: string; clear_api_key?: boolean },
  ): Promise<ProvidersState> {
    return requestJson<ProvidersState>(`api/providers/${providerId}`, jsonInit('PUT', payload));
  },

  async activateProvider(providerId: string): Promise<ProvidersState> {
    return requestJson<ProvidersState>(`api/providers/${providerId}/activate`, {
      method: 'POST',
    });
  },

  async testProvider(
    providerId: string,
    payload: { base_url?: string; model?: string; api_key?: string },
  ): Promise<TestProviderResponse> {
    return requestJson<TestProviderResponse>(`api/providers/${providerId}/test`, jsonInit('POST', payload));
  },

  async fetchModels(
    providerId: string,
    payload: { base_url?: string; model?: string; api_key?: string },
  ): Promise<ModelListResponse> {
    return requestJson<ModelListResponse>(`api/providers/${providerId}/models`, jsonInit('POST', payload));
  },

  async parseFile(file: File): Promise<ParsedDocument> {
    const form = new FormData();
    form.append('file', file);
    return requestJson<ParsedDocument>('api/parse', { method: 'POST', body: form });
  },

  async parseFileWithProgress(
    file: File,
    onProgress?: (progress: ParseProgress) => void,
    signal?: AbortSignal,
  ): Promise<ParsedDocument> {
    let lastPercent = 0;
    const emit = (next: ParseProgress) => {
      const clamped = Math.max(lastPercent, Math.min(100, Math.round(next.percent)));
      lastPercent = clamped;
      onProgress?.({ ...next, percent: clamped });
    };

    emit({
      stage: 'uploading',
      percent: 1,
      detail: 'Uploading document to local server…',
    });

    interface ParseJobSnapshot {
      job_id: string;
      status: string;
      stage?: string;
      percent?: number;
      current_page?: number | null;
      total_pages?: number | null;
      ocr_completed?: number | null;
      ocr_total?: number | null;
      detail?: string;
      document?: ParsedDocument;
      error?: string | null;
      status_code?: number | null;
    }

    // Step 1: Upload with XHR for real upload byte progress (0 -> 15%).
    const created = await new Promise<ParseJobSnapshot>((resolve, reject) => {
      if (signal?.aborted) {
        reject(new DOMException('Document parsing was cancelled.', 'AbortError'));
        return;
      }
      const xhr = new XMLHttpRequest();
      const form = new FormData();
      form.append('file', file);

      const onAbort = () => {
        xhr.abort();
        reject(new DOMException('Document parsing was cancelled.', 'AbortError'));
      };
      signal?.addEventListener('abort', onAbort, { once: true });

      xhr.upload.onprogress = (event) => {
        if (!event.lengthComputable || event.total <= 0) return;
        const pct = Math.min(15, Math.max(1, Math.round((event.loaded / event.total) * 15)));
        emit({
          stage: 'uploading',
          percent: pct,
          detail: pct >= 15 ? 'Upload complete. Starting local parser…' : 'Uploading document to local server…',
        });
      };

      xhr.onerror = () => {
        signal?.removeEventListener('abort', onAbort);
        reject(new ApiError('Could not reach the Glossaria backend. Is the server running?', 0));
      };
      xhr.onload = () => {
        signal?.removeEventListener('abort', onAbort);
        let parsed: Record<string, unknown> = {};
        try {
          parsed = xhr.responseText ? (JSON.parse(xhr.responseText) as Record<string, unknown>) : {};
        } catch {
          parsed = {};
        }
        if (xhr.status < 200 || xhr.status >= 300) {
          const detail =
            typeof parsed.detail === 'string' && parsed.detail
              ? parsed.detail
              : `Request failed (${xhr.status})`;
          reject(new ApiError(detail, xhr.status));
          return;
        }
        resolve(parsed as unknown as ParseJobSnapshot);
      };

      xhr.open('POST', 'api/parse/jobs');
      xhr.send(form);
    });

    const jobId = created.job_id;
    const toStage = (raw?: string): ParseProgressStage => {
      if (raw === 'ocr' || raw === 'finalizing' || raw === 'done' || raw === 'uploading') return raw;
      return 'reading';
    };
    const emitFromSnapshot = (snap: ParseJobSnapshot) => {
      const backendPct = typeof snap.percent === 'number' ? snap.percent : 0;
      const mapped = snap.status === 'done' ? 100 : Math.min(99, Math.round(15 + backendPct * 0.85));
      emit({
        stage: toStage(snap.stage),
        percent: mapped,
        detail: snap.detail || 'Processing document locally…',
        currentPage: snap.current_page ?? null,
        totalPages: snap.total_pages ?? null,
        ocrCompleted: snap.ocr_completed ?? null,
        ocrTotal: snap.ocr_total ?? null,
      });
    };

    emitFromSnapshot(created);

    // Step 2: Stream live progress via SSE + reliable polling fallback (handles mobile Safari / proxy buffering).
    return new Promise<ParsedDocument>((resolve, reject) => {
      let settled = false;
      let es: EventSource | null = null;
      let pollTimer: number | null = null;
      let lastEventAt = Date.now();

      const cleanup = () => {
        if (es) {
          es.close();
          es = null;
        }
        if (pollTimer !== null) {
          window.clearInterval(pollTimer);
          pollTimer = null;
        }
        signal?.removeEventListener('abort', onAbort);
      };

      const finishDoc = (doc: ParsedDocument, snap: ParseJobSnapshot) => {
        if (settled) return;
        settled = true;
        emitFromSnapshot({ ...snap, status: 'done', stage: 'done', percent: 100 });
        cleanup();
        resolve(doc);
      };

      const finishErr = (err: unknown) => {
        if (settled) return;
        settled = true;
        cleanup();
        reject(err);
      };

      const handleSnapshot = (snap: ParseJobSnapshot) => {
        lastEventAt = Date.now();
        if (snap.status === 'done' && snap.document) {
          finishDoc(snap.document, snap);
          return;
        }
        if (snap.status === 'cancelled') {
          finishErr(new DOMException(snap.error || 'Document parsing was cancelled.', 'AbortError'));
          return;
        }
        if (snap.status === 'error') {
          finishErr(new ApiError(snap.error || 'Could not parse that file.', snap.status_code || 422));
          return;
        }
        emitFromSnapshot(snap);
      };

      const onAbort = () => {
        void fetch(`api/parse/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' }).catch(() => undefined);
        finishErr(new DOMException('Document parsing was cancelled.', 'AbortError'));
      };
      if (signal?.aborted) {
        onAbort();
        return;
      }
      signal?.addEventListener('abort', onAbort, { once: true });

      const pollOnce = async () => {
        if (settled) return;
        try {
          const snap = await requestJson<ParseJobSnapshot>(`api/parse/jobs/${encodeURIComponent(jobId)}`);
          handleSnapshot(snap);
        } catch (err) {
          if (err instanceof ApiError && err.status === 404) {
            finishErr(err);
          }
        }
      };

      if (typeof EventSource !== 'undefined') {
        es = new EventSource(parseJobEventsUrl(jobId));
        es.onmessage = (event) => {
          try {
            const snap = JSON.parse(event.data) as ParseJobSnapshot;
            handleSnapshot(snap);
          } catch {
            // ignore malformed frame
          }
        };
        es.onerror = () => {
          // Keep polling fallback active; close broken EventSource to avoid tight reconnect loops.
          if (es) {
            es.close();
            es = null;
          }
          void pollOnce();
        };
      }

      pollTimer = window.setInterval(() => {
        if (!es || Date.now() - lastEventAt >= 900) {
          void pollOnce();
        }
      }, 450);
    });
  },

  async parseText(text: string, formatHint: 'auto' | 'txt' | 'md' = 'auto'): Promise<ParsedDocument> {
    const form = new FormData();
    form.append('text', text);
    form.append('format_hint', formatHint);
    return requestJson<ParsedDocument>('api/parse', { method: 'POST', body: form });
  },

  async createJob(document: ParsedDocument, settings: TranslationSettings): Promise<JobSummary> {
    return requestJson<JobSummary>('api/jobs', jsonInit('POST', { document, settings }));
  },

  async createBatch(
    files: File[],
    settings: TranslationSettings,
    title?: string,
  ): Promise<BatchSummary> {
    const form = new FormData();
    for (const file of files) form.append('files', file, file.name);
    form.append('settings', JSON.stringify(settings));
    if (title?.trim()) form.append('title', title.trim());
    return requestJson<BatchSummary>('api/batches', { method: 'POST', body: form });
  },

  async getBatch(batchId: string): Promise<BatchSummary> {
    return requestJson<BatchSummary>(`api/batches/${encodeURIComponent(batchId)}`);
  },

  async cancelBatch(batchId: string): Promise<BatchSummary> {
    return requestJson<BatchSummary>(`api/batches/${encodeURIComponent(batchId)}/cancel`, {
      method: 'POST',
    });
  },

  async cancelBatchItem(batchId: string, itemId: string): Promise<BatchSummary> {
    return requestJson<BatchSummary>(
      `api/batches/${encodeURIComponent(batchId)}/documents/${encodeURIComponent(itemId)}/cancel`,
      { method: 'POST' },
    );
  },

  async retryBatch(batchId: string, itemIds?: string[]): Promise<BatchSummary> {
    const payload = itemIds ? { item_ids: itemIds } : {};
    return requestJson<BatchSummary>(
      `api/batches/${encodeURIComponent(batchId)}/retry`,
      jsonInit('POST', payload),
    );
  },

  async retryBatchItem(batchId: string, itemId: string): Promise<BatchSummary> {
    return requestJson<BatchSummary>(
      `api/batches/${encodeURIComponent(batchId)}/documents/${encodeURIComponent(itemId)}/retry`,
      { method: 'POST' },
    );
  },

  async getJob(jobId: string): Promise<JobSummary> {
    return requestJson<JobSummary>(`api/jobs/${jobId}`);
  },

  async cancelJob(jobId: string): Promise<JobSummary> {
    return requestJson<JobSummary>(`api/jobs/${jobId}/cancel`, { method: 'POST' });
  },

  async retryJob(jobId: string, blockIndices?: number[]): Promise<JobSummary> {
    const payload = blockIndices ? { block_indices: blockIndices } : {};
    return requestJson<JobSummary>(`api/jobs/${jobId}/retry`, jsonInit('POST', payload));
  },

  async listHistory(query = '', limit = 40, offset = 0): Promise<HistoryListResponse> {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (query.trim()) params.set('q', query.trim());
    return requestJson<HistoryListResponse>(`api/history?${params.toString()}`);
  },

  async getHistory(recordId: string): Promise<HistoryRecord> {
    return requestJson<HistoryRecord>(`api/history/${recordId}`);
  },

  async patchHistory(
    recordId: string,
    payload: { output_blocks?: OutputBlock[]; title?: string },
  ): Promise<{ ok: boolean; id: string; title: string; status: string; updated_at: string }> {
    return requestJson(`api/history/${recordId}`, jsonInit('PATCH', payload));
  },

  async deleteHistory(recordId: string): Promise<{ ok: boolean; id: string }> {
    return requestJson(`api/history/${recordId}`, { method: 'DELETE' });
  },

  async exportDocument(payload: {
    format: string;
    job_id?: string;
    batch_id?: string;
    document?: ParsedDocument;
    output_blocks?: OutputBlock[];
    title?: string;
    target_language?: string;
  }): Promise<{ blob: Blob; filename: string; notice?: string }> {
    let response: Response;
    try {
      response = await fetch('api/export', jsonInit('POST', payload));
    } catch {
      throw new ApiError('Could not reach the Glossaria backend. Is the server running?', 0);
    }
    if (!response.ok) throw await errorFromResponse(response);
    const blob = await response.blob();
    const notice = response.headers.get('X-Glossaria-Notice') || undefined;
    const encoded = response.headers.get('X-Glossaria-Filename');
    let filename = `${(payload.title || 'translation').replace(/[^\w.-]+/g, '-')}.${payload.format}`;
    if (encoded) {
      try {
        filename = decodeURIComponent(encoded);
      } catch {
        // keep the fallback name
      }
    }
    return { blob, filename, notice };
  },
};

export function jobEventsUrl(jobId: string, after = 0): string {
  return `api/jobs/${encodeURIComponent(jobId)}/events?after=${Math.max(0, Math.floor(after))}`;
}

export function batchEventsUrl(batchId: string, after = 0): string {
  return `api/batches/${encodeURIComponent(batchId)}/events?after=${Math.max(0, Math.floor(after))}`;
}

export function exportFormatsFor(catalog: Catalog | null): ExportFormat[] {
  if (catalog) return catalog.exportFormats;
  return [
    { id: 'docx', label: 'Word (.docx)', extension: 'docx', mime: '' },
    { id: 'pdf', label: 'PDF (.pdf)', extension: 'pdf', mime: '' },
    { id: 'md', label: 'Markdown (.md)', extension: 'md', mime: '' },
    { id: 'txt', label: 'Plain text (.txt)', extension: 'txt', mime: '' },
    { id: 'html', label: 'HTML (.html)', extension: 'html', mime: '' },
    { id: 'json', label: 'Structured JSON (.json)', extension: 'json', mime: '' },
    { id: 'srt', label: 'SubRip subtitles (.srt)', extension: 'srt', mime: '' },
    { id: 'vtt', label: 'WebVTT subtitles (.vtt)', extension: 'vtt', mime: '' },
    { id: 'xlsx', label: 'Excel workbook (.xlsx)', extension: 'xlsx', mime: '' },
    { id: 'csv', label: 'CSV (.csv)', extension: 'csv', mime: '' },
  ];
}

export const PREF_DEFAULTS: Prefs = {
  sourceLanguage: 'auto',
  targetLanguage: 'es',
  style: 'natural',
};

export function parseJobEventsUrl(jobId: string): string {
  return `api/parse/jobs/${encodeURIComponent(jobId)}/events`;
}
