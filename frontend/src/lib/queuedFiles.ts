import { fileFormatLabel } from './utils';

export interface PendingQueueFile {
  id: string;
  file: File;
  name: string;
  size: number;
  format: string;
}

export function makeQueueId(): string {
  return `file-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function queuedFileFromFile(file: File, id: string = makeQueueId()): PendingQueueFile {
  const name = file.name || 'Untitled document';
  return {
    id,
    file,
    name,
    size: file.size,
    format: fileFormatLabel(name),
  };
}

/**
 * A single chosen file keeps the direct parse-and-translate flow. More than one
 * file (or adding to an existing selection) builds an explicit queue instead.
 */
export function shouldQueueFiles(existingCount: number, incomingCount: number): boolean {
  return existingCount > 0 || incomingCount > 1;
}
