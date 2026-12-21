import type { Block, Language, OutputBlock } from '../types';

export function cn(...values: Array<string | false | null | undefined>): string {
  return values.filter(Boolean).join(' ');
}

export function formatNumber(value: number): string {
  try {
    return new Intl.NumberFormat().format(value);
  } catch {
    return String(value);
  }
}

export function languageName(code: string | null | undefined, languages: Language[]): string {
  if (!code) return 'Unknown';
  return languages.find((language) => language.code === code)?.name || code;
}

export function isRtlLanguage(code: string | null | undefined): boolean {
  if (!code) return false;
  return ['ar', 'he', 'fa', 'ur', 'yi', 'ps', 'sd', 'ug', 'dv'].includes(code.split('-')[0].toLowerCase());
}

export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  const time = date.getTime();
  if (Number.isNaN(time)) return '';
  const diffSeconds = Math.round((time - Date.now()) / 1000);
  const abs = Math.abs(diffSeconds);
  if (abs < 45) return 'just now';
  const formatter = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' });
  const units: Array<[Intl.RelativeTimeFormatUnit, number]> = [
    ['year', 31536000],
    ['month', 2592000],
    ['week', 604800],
    ['day', 86400],
    ['hour', 3600],
    ['minute', 60],
  ];
  for (const [unit, seconds] of units) {
    if (abs >= seconds) {
      return formatter.format(Math.round(diffSeconds / seconds), unit);
    }
  }
  return formatter.format(diffSeconds, 'second');
}

export function absoluteTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: 'medium',
      timeStyle: 'short',
    }).format(date);
  } catch {
    return date.toLocaleString();
  }
}

/** Mirror of the server's initial output-block construction. */
export function makeInitialOutputBlocks(blocks: Block[]): OutputBlock[] {
  return blocks.map((block) => {
    const translatable = needsTranslation(block);
    if (translatable) {
      return {
        ...block,
        rows: block.type === 'table' ? (block.rows || []).map((row) => row.map(() => '')) : block.rows,
        text: '',
        status: 'pending',
        error: null,
      } satisfies OutputBlock;
    }
    return { ...block, status: 'kept', error: null } satisfies OutputBlock;
  });
}

export function needsTranslation(block: Block): boolean {
  if (!block.translatable || block.type === 'code') return false;
  if (block.type === 'table') {
    return Boolean(block.rows && block.rows.some((row) => row.some((cell) => cell.trim() !== '')));
  }
  return Boolean(block.text && block.text.trim() !== '');
}

export function resetOutputBlock(block: OutputBlock, source: Block): OutputBlock {
  return {
    ...block,
    status: 'pending',
    error: null,
    text: '',
    rows: source.type === 'table' ? (source.rows || []).map((row) => row.map(() => '')) : block.rows,
  };
}

/** Markers for ordered/bulleted lists, matching server-side numbering rules. */
export function computeListMarkers(blocks: Array<Block | OutputBlock>): Array<string | null> {
  const counters: Record<number, number> = {};
  return blocks.map((block) => {
    if (block.type !== 'list_item') {
      Object.keys(counters).forEach((key) => delete counters[Number(key)]);
      return null;
    }
    const level = Math.max(1, block.level || 1);
    if (block.ordered) {
      const value = (counters[level] || 0) + 1;
      counters[level] = value;
      Object.keys(counters)
        .map(Number)
        .filter((key) => key > level)
        .forEach((key) => delete counters[key]);
      return `${value}.`;
    }
    Object.keys(counters)
      .map(Number)
      .filter((key) => key >= level)
      .forEach((key) => delete counters[key]);
    return '•';
  });
}

export function blockToText(block: Block | OutputBlock): string {
  if (block.type === 'table') {
    return (block.rows || []).map((row) => row.join('\t')).join('\n');
  }
  return block.text || '';
}

export function tableRowsText(block: Block | OutputBlock): string {
  return (block.rows || []).map((row) => row.join('\t')).join('\n');
}

/** Clean plain-text rendering of translated blocks for the Copy button. */
export function blocksToPlainText(blocks: Array<Block | OutputBlock>): string {
  const markers = computeListMarkers(blocks);
  const parts: string[] = [];
  let previousType: string | null = null;
  blocks.forEach((block, index) => {
    const isDone = !('status' in block) || block.status === 'done' || block.status === 'kept';
    if (!isDone) {
      previousType = null;
      return;
    }
    let text = '';
    if (block.type === 'table') {
      text = (block.rows || []).map((row) => row.join(' | ')).join('\n');
    } else {
      text = (block.text || '').replace(/\s+$/, '');
    }
    if (!text.trim()) {
      previousType = null;
      return;
    }
    if (block.type === 'heading') {
      text = text.replace(/\s+/g, ' ').trim();
    } else if (block.type === 'list_item') {
      const marker = markers[index] || '•';
      const indent = '  '.repeat(Math.max(0, (block.level || 1) - 1));
      const prefix = `${indent}${marker} `;
      text = text
        .split('\n')
        .map((line, lineIndex) => (lineIndex === 0 ? `${prefix}${line}` : `${' '.repeat(prefix.length)}${line}`))
        .join('\n');
    } else if (block.type === 'subtitle') {
      if (block.start && block.end) {
        text = `[${String(block.start).replace(',', '.')} --> ${String(block.end).replace(',', '.')}] ${text}`;
      }
    } else if (block.type === 'key_value' && block.key_path && !block.attrs?.definition_term) {
      text = `${block.key_path}: ${text}`;
    }
    const tight = block.type === 'list_item' && previousType === 'list_item';
    if (parts.length) parts.push(tight ? '\n' : '\n\n');
    parts.push(text);
    previousType = block.type;
  });
  return parts.join('').replace(/\n+$/, '') + '\n';
}

export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fall through to the legacy path
  }
  try {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', 'true');
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function listMarkerFor(block: Block | OutputBlock, index: number, markers: Array<string | null>): string {
  if (block.type !== 'list_item') return '';
  return markers[index] || (block.ordered ? '1.' : '•');
}

export function fileAcceptList(preferred: Array<{ extensions: string[] }> | undefined): string {
  if (preferred && preferred.length) {
    return preferred.flatMap((format) => format.extensions).join(',');
  }
  return [
    '.txt',
    '.md',
    '.markdown',
    '.pdf',
    '.docx',
    '.odt',
    '.pptx',
    '.xlsx',
    '.csv',
    '.tsv',
    '.html',
    '.htm',
    '.epub',
    '.rtf',
    '.srt',
    '.vtt',
    '.json',
    '.yaml',
    '.yml',
    '.po',
    '.pot',
    '.png',
    '.jpg',
    '.jpeg',
    '.webp',
    '.bmp',
    '.tif',
    '.tiff',
    '.gif',
    '.log',
  ].join(',');
}

const FILE_FORMAT_LABELS: Record<string, string> = {
  txt: 'Text',
  text: 'Text',
  log: 'Text',
  md: 'Markdown',
  markdown: 'Markdown',
  pdf: 'PDF',
  docx: 'Word',
  odt: 'OpenDocument',
  pptx: 'PowerPoint',
  xlsx: 'Excel',
  xlsm: 'Excel',
  csv: 'CSV',
  tsv: 'TSV',
  html: 'HTML',
  htm: 'HTML',
  xhtml: 'HTML',
  epub: 'EPUB',
  rtf: 'RTF',
  srt: 'SubRip',
  vtt: 'WebVTT',
  json: 'JSON',
  yaml: 'YAML',
  yml: 'YAML',
  po: 'Gettext PO',
  pot: 'Gettext PO',
  png: 'Image',
  jpg: 'Image',
  jpeg: 'Image',
  webp: 'Image',
  bmp: 'Image',
  tif: 'Image',
  tiff: 'Image',
  gif: 'Image',
};

export function fileExtension(filename: string): string {
  const name = filename.toLowerCase();
  const dot = name.lastIndexOf('.');
  if (dot < 0 || dot === name.length - 1) return '';
  return name.slice(dot + 1);
}

export function fileFormatLabel(filename: string): string {
  const extension = fileExtension(filename);
  if (!extension) return 'Document';
  return FILE_FORMAT_LABELS[extension] || extension.toUpperCase();
}

export function truncateMiddle(value: string, head = 8, tail = 6): string {
  if (value.length <= head + tail + 1) return value;
  return `${value.slice(0, head)}…${value.slice(-tail)}`;
}

const WORD_RE = /[\w\u00C0-\uFFFF]+/g;

export function countWords(text: string | null | undefined): number {
  if (!text) return 0;
  const matches = text.match(WORD_RE);
  return matches ? matches.length : 0;
}

export function blockWordCount(block: Block | OutputBlock): number {
  if (block.type === 'table') {
    const text = (block.rows || []).map((row) => row.join('\t')).join('\n');
    return countWords(text);
  }
  return countWords(block.text || '');
}

export function computeTranslationPercent(params: {
  translatedWords: number;
  totalWords: number;
  doneBlocks: number;
  totalBlocks: number;
  status: string;
}): number {
  const { translatedWords, totalWords, doneBlocks, totalBlocks, status } = params;
  if (status === 'completed') return 100;
  if (totalBlocks <= 0) {
    return status === 'completed' || status === 'partial' || status === 'cancelled' || status === 'error'
      ? 100
      : 0;
  }
  if (doneBlocks >= totalBlocks) return 100;
  const raw =
    totalWords > 0
      ? Math.round((Math.max(0, Math.min(translatedWords, totalWords)) / totalWords) * 100)
      : Math.round((Math.max(0, Math.min(doneBlocks, totalBlocks)) / totalBlocks) * 100);
  if (status === 'running' || status === 'translating') {
    return Math.max(0, Math.min(99, raw));
  }
  return Math.max(0, Math.min(100, raw));
}
