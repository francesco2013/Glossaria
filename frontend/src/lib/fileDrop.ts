import { useCallback, useMemo, useRef, useState } from 'react';
import type { DragEvent } from 'react';

export function droppedFiles(dataTransfer: DataTransfer | null): File[] {
  if (!dataTransfer) return [];
  const files = Array.from(dataTransfer.files || []);
  if (files.length) return files;
  const items = dataTransfer.items ? Array.from(dataTransfer.items) : [];
  const fallback: File[] = [];
  for (const item of items) {
    if (item.kind !== 'file') continue;
    const file = item.getAsFile();
    if (file) fallback.push(file);
  }
  return fallback;
}

function carriesFiles(event: DragEvent<HTMLElement>): boolean {
  return Array.from(event.dataTransfer?.types || []).includes('Files');
}

/**
 * Shared drag-and-drop support for every upload entry point.
 *
 * When nested drop zones exist, the innermost zone handles the files first and
 * marks the event as handled (`preventDefault`). Outer zones still clear their
 * own highlight but do not enqueue the same files twice.
 */
export function useFileDrop(onFiles: (files: File[]) => void, disabled = false) {
  const depthRef = useRef(0);
  const [active, setActive] = useState(false);

  const onDragEnter = useCallback(
    (event: DragEvent<HTMLElement>) => {
      if (disabled || !carriesFiles(event)) return;
      event.preventDefault();
      depthRef.current += 1;
      setActive(true);
    },
    [disabled],
  );

  const onDragOver = useCallback(
    (event: DragEvent<HTMLElement>) => {
      if (disabled || !carriesFiles(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
    },
    [disabled],
  );

  const onDragLeave = useCallback(
    (event: DragEvent<HTMLElement>) => {
      if (disabled || !carriesFiles(event)) return;
      depthRef.current = Math.max(0, depthRef.current - 1);
      if (depthRef.current === 0) setActive(false);
    },
    [disabled],
  );

  const onDrop = useCallback(
    (event: DragEvent<HTMLElement>) => {
      if (disabled || !carriesFiles(event)) return;
      const alreadyHandled = event.defaultPrevented;
      event.preventDefault();
      depthRef.current = 0;
      setActive(false);
      if (alreadyHandled) return;
      const files = droppedFiles(event.dataTransfer);
      if (files.length) onFiles(files);
    },
    [disabled, onFiles],
  );

  const dropProps = useMemo(
    () => ({ onDragEnter, onDragOver, onDragLeave, onDrop }),
    [onDragEnter, onDragOver, onDragLeave, onDrop],
  );

  return { active, dropProps };
}
