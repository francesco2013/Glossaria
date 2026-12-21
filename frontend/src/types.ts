export type BlockType =
  | 'heading'
  | 'paragraph'
  | 'list_item'
  | 'table'
  | 'code'
  | 'subtitle'
  | 'quote'
  | 'key_value'
  | 'caption';

export type BlockStatus = 'pending' | 'translating' | 'done' | 'error' | 'cancelled' | 'kept';

export interface Block {
  id: string;
  type: BlockType;
  text: string;
  rows?: string[][] | null;
  level?: number | null;
  ordered?: boolean | null;
  start?: string | null;
  end?: string | null;
  key_path?: string | null;
  translatable: boolean;
  attrs: Record<string, unknown>;
}

export interface OutputBlock extends Block {
  status: BlockStatus;
  error?: string | null;
}

export interface DocumentMetadata {
  format_label: string;
  page_count: number | null;
  page_count_estimated: boolean;
  word_count: number;
  char_count: number;
  block_count: number;
  translatable_block_count: number;
  table_count: number;
  encoding?: string | null;
}

export interface ParsedDocument {
  format: string;
  filename?: string | null;
  title?: string | null;
  blocks: Block[];
  metadata: DocumentMetadata;
  warnings: string[];
  detected_language?: string | null;
  detected_language_confidence?: number | null;
  default_export: string;
  source_data?: Record<string, unknown> | null;
}

export interface Language {
  code: string;
  name: string;
  native: string;
}

export interface StyleOption {
  id: string;
  name: string;
  description: string;
}

export interface InputFormat {
  id: string;
  label: string;
  extensions: string[];
}

export interface ExportFormat {
  id: string;
  label: string;
  extension: string;
  mime: string;
}

export interface FormatsCatalog {
  input: InputFormat[];
  exports: ExportFormat[];
  defaults: Record<string, string>;
  registered_parsers: string[];
  registered_exporters: string[];
}

export interface Catalog {
  languages: Language[];
  styles: StyleOption[];
  inputFormats: InputFormat[];
  exportFormats: ExportFormat[];
  defaults: Record<string, string>;
}

export interface GlossaryTerm {
  source: string;
  target: string;
  do_not_translate: boolean;
}

export interface TranslationSettings {
  provider: string;
  model?: string | null;
  source_language: string;
  target_language: string;
  style: string;
  glossary: GlossaryTerm[];
  chunk_chars?: number;
  context_chars?: number;
}

export interface ProviderInfo {
  id: string;
  name: string;
  description: string;
  base_url: string;
  default_base_url: string;
  base_url_editable: boolean;
  api_key_required: boolean;
  env_vars: string[];
  homepage: string;
  default_models: string[];
  default_model: string;
  model: string;
  has_api_key: boolean;
  api_key_masked?: string | null;
  key_origin?: 'config' | 'environment' | 'draft' | null;
  key_env_var?: string | null;
  configured: boolean;
  cold_start?: boolean;
  kind?: 'cloud' | 'local';
  active: boolean;
}

export interface ProvidersState {
  active_provider: string;
  providers: ProviderInfo[];
  config_warning?: string | null;
  onboarding_completed?: boolean;
}

export interface SetupState {
  completed: boolean;
  data_dir: string;
  config_file: string;
  database_file: string;
}

export type JobStatus = 'idle' | 'running' | 'completed' | 'partial' | 'cancelled' | 'error';

export type DocumentState =
  | 'queued'
  | 'parsing'
  | 'translating'
  | 'completed'
  | 'failed'
  | 'cancelled';

export interface BatchItemSummary {
  item_id: string;
  index: number;
  position: number;
  filename?: string | null;
  title?: string | null;
  format?: string | null;
  size: number;
  state: DocumentState;
  error?: string | null;
  job_id?: string | null;
  history_id?: string | null;
  translated_blocks: number;
  total_translatable_blocks: number;
  translated_words?: number;
  total_translatable_words?: number;
  total_blocks: number;
  chunk_count: number;
  progress: number;
}

export interface BatchSummary {
  batch_id: string;
  id: string;
  title: string;
  status: JobStatus;
  error?: string | null;
  run_id: number;
  documents: BatchItemSummary[];
  total_documents: number;
  current_index: number;
  current_item_id?: string | null;
  completed_documents: number;
  failed_documents: number;
  cancelled_documents: number;
  pending_documents: number;
  translated_blocks: number;
  total_translatable_blocks: number;
  translated_words?: number;
  total_translatable_words?: number;
  provider: string;
  model?: string | null;
  target_language: string;
  created_at: string;
  updated_at: string;
}

export interface JobSummary {
  job_id: string;
  id: string;
  title: string;
  status: JobStatus;
  error?: string | null;
  run_id: number;
  translated_blocks: number;
  total_translatable_blocks: number;
  translated_words?: number;
  total_translatable_words?: number;
  progress_percent?: number;
  total_blocks: number;
  chunk_count: number;
  provider: string;
  model?: string | null;
  target_language: string;
  batch_id?: string | null;
  batch_index?: number | null;
}

export interface HistoryItem {
  id: string;
  title: string;
  status: string;
  source_language?: string | null;
  target_language?: string | null;
  style?: string | null;
  provider?: string | null;
  model?: string | null;
  source_format?: string | null;
  default_export?: string | null;
  word_count: number;
  char_count: number;
  page_count?: number | null;
  created_at: string;
  updated_at: string;
  excerpt_source: string;
  excerpt_translated: string;
  batch_id?: string | null;
  batch_index?: number | null;
}

export interface HistoryRecord extends HistoryItem {
  settings: TranslationSettings;
  document: ParsedDocument;
  output_blocks: OutputBlock[];
  error?: string | null;
}

export interface HistoryListResponse {
  items: HistoryItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface ModelListResponse {
  models: string[];
  source: 'live' | 'fallback';
  warning?: string | null;
}

export interface TestProviderResponse {
  ok: boolean;
  message: string;
  latency_ms?: number | null;
  models_count?: number;
}

export interface Prefs {
  sourceLanguage: string;
  targetLanguage: string;
  style: string;
}

export type SidebarTab = 'history' | 'glossary' | 'providers';

export interface ToastInput {
  kind: 'success' | 'error' | 'info' | 'warning';
  title: string;
  description?: string;
}

export type ParseProgressStage = 'uploading' | 'reading' | 'ocr' | 'finalizing' | 'done';

export interface ParseProgress {
  stage: ParseProgressStage;
  percent: number;
  detail: string;
  currentPage?: number | null;
  totalPages?: number | null;
  ocrCompleted?: number | null;
  ocrTotal?: number | null;
}
