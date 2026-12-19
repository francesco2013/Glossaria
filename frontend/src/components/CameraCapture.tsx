import { useCallback, useEffect, useRef, useState } from 'react';
import { Camera, CameraOff, Check, RefreshCw, RotateCcw, X } from 'lucide-react';
import { cn } from '../lib/utils';
import { Spinner } from './ui';

interface CameraCaptureProps {
  onCapture: (file: File) => void;
  onClose: () => void;
  onFallback: () => void;
}

type CameraStatus = 'starting' | 'live' | 'error';
type FacingMode = 'environment' | 'user';

function errorName(error: unknown): string | undefined {
  if (typeof DOMException !== 'undefined' && error instanceof DOMException) return error.name;
  if (error && typeof error === 'object' && 'name' in error) {
    const name = (error as { name?: unknown }).name;
    return typeof name === 'string' ? name : undefined;
  }
  return undefined;
}

function cameraErrorMessage(error: unknown): string {
  switch (errorName(error)) {
    case 'NotAllowedError':
    case 'PermissionDeniedError':
    case 'SecurityError':
      return 'Camera permission was denied or blocked. Allow camera access in your browser settings, or use the system camera instead.';
    case 'NotFoundError':
    case 'DevicesNotFoundError':
      return 'No camera was found on this device. Use the system camera or open an image instead.';
    case 'NotReadableError':
    case 'TrackStartError':
      return 'The camera is busy in another app or could not be started. Close other camera apps and try again.';
    case 'OverconstrainedError':
      return 'This camera does not support the requested mode. Try switching cameras or use the system camera.';
    default:
      return 'The camera could not be started. Check browser permissions and try again, or use the system camera.';
  }
}

export function CameraCapture({ onCapture, onClose, onFallback }: CameraCaptureProps) {
  const [facing, setFacing] = useState<FacingMode>('environment');
  const [status, setStatus] = useState<CameraStatus>('starting');
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewBlob, setPreviewBlob] = useState<Blob | null>(null);

  const videoRef = useRef<HTMLVideoElement>(null);
  const previewUrlRef = useRef<string | null>(null);
  const previewBlobRef = useRef<Blob | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        onCloseRef.current();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const focusTimer = window.setTimeout(() => panelRef.current?.focus(), 30);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.clearTimeout(focusTimer);
      previouslyFocused?.focus?.();
    };
  }, []);

  // Start the live preview whenever there is no captured photo to review.
  // Switching cameras, retrying, and leaving the preview all re-run this effect.
  useEffect(() => {
    if (previewUrl) return;
    let cancelled = false;
    let stream: MediaStream | null = null;
    const video = videoRef.current;

    async function start() {
      setStatus('starting');
      setError(null);
      if (!navigator.mediaDevices?.getUserMedia) {
        setStatus('error');
        setError(
          'This browser cannot open the camera directly. Use the system camera button, or open the app over HTTPS / localhost for in-app capture.',
        );
        return;
      }
      try {
        try {
          stream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: { ideal: facing } },
            audio: false,
          });
        } catch (firstError) {
          const name = errorName(firstError);
          if (name === 'OverconstrainedError' || name === 'NotFoundError') {
            stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
          } else {
            throw firstError;
          }
        }
        if (cancelled) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        if (video) {
          video.srcObject = stream;
          try {
            await video.play();
          } catch {
            // Some mobile browsers wait for a user gesture before painting the
            // stream. The preview is still live; the shutter button works now.
          }
        }
        if (!cancelled) setStatus('live');
      } catch (startError) {
        if (!cancelled) {
          setStatus('error');
          setError(cameraErrorMessage(startError));
        }
      }
    }

    void start();
    return () => {
      cancelled = true;
      if (stream) stream.getTracks().forEach((track) => track.stop());
      if (video) video.srcObject = null;
    };
  }, [attempt, facing, previewUrl]);

  useEffect(
    () => () => {
      if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    },
    [],
  );

  const handleRetake = useCallback(() => {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
      previewUrlRef.current = null;
    }
    previewBlobRef.current = null;
    setPreviewBlob(null);
    setPreviewUrl(null);
    setError(null);
  }, []);

  function takePhoto() {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return;
    const maxEdge = 2200;
    const scale = Math.min(1, maxEdge / Math.max(video.videoWidth, video.videoHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    const context = canvas.getContext('2d');
    if (!context) return;
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          setStatus('error');
          setError('The photo could not be captured. Try again, or use the system camera.');
          return;
        }
        if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
        const url = URL.createObjectURL(blob);
        previewUrlRef.current = url;
        previewBlobRef.current = blob;
        setPreviewBlob(blob);
        setPreviewUrl(url);
      },
      'image/jpeg',
      0.92,
    );
  }

  function usePhoto() {
    const blob = previewBlobRef.current;
    if (!blob) return;
    const stamp = new Date().toISOString().replace(/[^0-9]/g, '').slice(0, 14);
    const file = new File([blob], `camera-${stamp}.jpg`, { type: 'image/jpeg' });
    onCapture(file);
  }

  return (
    <div
      className="fixed inset-0 z-[115] flex items-center justify-center bg-black/75 p-3 backdrop-blur-md sm:p-6"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="camera-title"
        tabIndex={-1}
        className="flex max-h-[94vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-border bg-panel shadow-lift outline-none animate-slide-up"
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-border/70 px-5 py-4 sm:px-7">
          <div>
            <p className="text-[9.5px] font-semibold uppercase tracking-[0.2em] text-accent">Camera capture</p>
            <h2
              id="camera-title"
              className="mt-1 font-display text-[24px] font-medium leading-tight tracking-[-0.012em] text-ink"
            >
              Take a photo to translate
            </h2>
          </div>
          <button type="button" className="icon-btn -mr-1 -mt-1" onClick={onClose} aria-label="Close camera">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5 sm:px-7">
          {previewUrl ? (
            <img
              src={previewUrl}
              alt="Captured photo preview"
              className="mx-auto max-h-[56vh] w-full rounded-xl border border-border/80 bg-black object-contain"
            />
          ) : (
            <div className="relative overflow-hidden rounded-xl border border-border/80 bg-black">
              <div className="aspect-video w-full">
                <video
                  ref={videoRef}
                  autoPlay
                  playsInline
                  muted
                  aria-label="Camera preview"
                  className={cn('h-full w-full object-contain', status !== 'live' && 'opacity-0')}
                />
              </div>

              {status === 'starting' ? (
                <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 px-6 text-center text-white">
                  <Spinner className="h-6 w-6 text-accent" />
                  <p className="text-[12.5px] font-medium">Starting the camera…</p>
                  <p className="text-[11px] text-white/65">Allow camera access if your browser asks.</p>
                </div>
              ) : null}

              {status === 'error' ? (
                <div
                  role="alert"
                  className="absolute inset-0 flex flex-col items-center justify-center gap-2.5 bg-black/90 px-6 text-center"
                >
                  <CameraOff className="h-7 w-7 text-warning" />
                  <p className="max-w-md text-[12.5px] leading-relaxed text-white/90">{error}</p>
                </div>
              ) : null}

              {status === 'live' ? (
                <span className="absolute left-3 top-3 inline-flex items-center gap-1.5 rounded-full bg-black/55 px-2.5 py-1 text-[10px] font-medium text-white backdrop-blur">
                  <Camera className="h-3 w-3" />
                  {facing === 'environment' ? 'Rear camera' : 'Front camera'}
                </span>
              ) : null}
            </div>
          )}

          <p className="mt-3 text-[11.5px] leading-relaxed text-muted">
            {previewUrl
              ? 'Check that the text is sharp and fully in frame. Glossaria reads the photo locally with OCR and detects its language automatically.'
              : 'Point at a page, receipt, sign, or any printed text. The photo stays local, is read with OCR, and its language is detected automatically before you translate it.'}
          </p>
        </div>

        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-border/70 bg-panel2/25 px-5 py-3.5 sm:px-7">
          {previewUrl ? (
            <>
              <button type="button" className="btn btn-ghost btn-sm" onClick={handleRetake}>
                <RotateCcw className="h-3.5 w-3.5" />
                Retake
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={usePhoto}
                disabled={!previewBlob}
              >
                <Check className="h-3.5 w-3.5" />
                Use this photo
              </button>
            </>
          ) : (
            <>
              <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
                Cancel
              </button>
              <div className="flex flex-wrap items-center justify-end gap-2">
                {status === 'error' ? (
                  <>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setAttempt((value) => value + 1)}
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Try again
                    </button>
                    <button type="button" className="btn btn-primary btn-sm" onClick={onFallback}>
                      <Camera className="h-3.5 w-3.5" />
                      Use system camera
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setFacing((value) => (value === 'environment' ? 'user' : 'environment'))}
                      disabled={status !== 'live'}
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      Switch camera
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={takePhoto}
                      disabled={status !== 'live'}
                    >
                      <Camera className="h-3.5 w-3.5" />
                      Take photo
                    </button>
                  </>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
