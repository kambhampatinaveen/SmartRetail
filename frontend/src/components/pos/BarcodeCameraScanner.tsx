import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { BrowserMultiFormatReader, type IScannerControls } from "@zxing/browser";
import { CameraOff, Flashlight, FlashlightOff, Upload } from "lucide-react";
import { toast } from "sonner";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { extractApiError } from "@/lib/api";
import {
  FrameConfirmTracker,
  inferBarcodeType,
  normalizeBarcode,
  verifyBarcodeCheckDigit,
} from "@/lib/barcode";
import { playTone } from "@/lib/beep";
import { scanBarcodeImage } from "@/lib/posApi";
import type { POSProduct } from "@/types/pos";

interface BarcodeCameraScannerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDetected: (
    barcode: string,
    product?: POSProduct | null,
    barcodeType?: string
  ) => void;
  lookup?: boolean;
  continuous?: boolean;
}

const DUPLICATE_COOLDOWN_MS = 1500;
const CAPTURE_INTERVAL_MS = 250;
const MAX_FRAME_WIDTH = 800;

export function BarcodeCameraScanner({
  open,
  onOpenChange,
  onDetected,
  lookup = false,
  continuous = false,
}: BarcodeCameraScannerProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const zxingControlsRef = useRef<IScannerControls | null>(null);
  const inFlightRef = useRef(false);
  const frameTrackerRef = useRef(new FrameConfirmTracker(2));
  const lastScanRef = useRef<{ code: string; at: number }>({ code: "", at: 0 });
  const timerRef = useRef<number | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [fallbackActive, setFallbackActive] = useState(false);
  const [torchSupported, setTorchSupported] = useState(false);
  const [torchOn, setTorchOn] = useState(false);
  const [uploadingPhoto, setUploadingPhoto] = useState(false);
  const [confirmHint, setConfirmHint] = useState<string | null>(null);

  const stopAll = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    zxingControlsRef.current?.stop();
    zxingControlsRef.current = null;
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    inFlightRef.current = false;
    frameTrackerRef.current.reset();
    setTorchOn(false);
    setTorchSupported(false);
    setConfirmHint(null);
  }, []);

  const handleCandidate = useCallback(
    (
      rawCode: string,
      reportedType?: string | null,
      product?: POSProduct | null,
      skipFrameConfirm = false
    ) => {
      const code = normalizeBarcode(rawCode);
      if (!code) return;
      const btype = inferBarcodeType(code, reportedType);

      // Strictly reject EAN-13 / EAN-8 / UPC-A misreads with invalid check digits.
      if (!verifyBarcodeCheckDigit(code, btype)) {
        return;
      }

      if (!skipFrameConfirm) {
        const confirmed = frameTrackerRef.current.push(code);
        if (!confirmed) {
          setConfirmHint(`Hold steady… confirming ${btype} ${code}`);
          return;
        }
      }
      setConfirmHint(null);

      const now = Date.now();
      if (
        lastScanRef.current.code === code &&
        now - lastScanRef.current.at < DUPLICATE_COOLDOWN_MS
      ) {
        return;
      }
      lastScanRef.current = { code, at: now };
      playTone("success");
      try {
        navigator.vibrate?.(70);
      } catch {
        // Ignore unsupported vibration API
      }
      onDetected(code, product, btype);
      if (!continuous) {
        stopAll();
        onOpenChange(false);
      }
    },
    [continuous, onDetected, onOpenChange, stopAll]
  );

  const startZxingFallback = useCallback(async () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    frameTrackerRef.current.reset();
    setFallbackActive(true);
    try {
      const reader = new BrowserMultiFormatReader();
      if (!videoRef.current) return;
      const controls = await reader.decodeFromVideoDevice(
        undefined,
        videoRef.current,
        (result) => {
          if (!result) return;
          const text = result.getText();
          const formatName =
            typeof result.getBarcodeFormat === "function"
              ? String(result.getBarcodeFormat())
              : null;
          handleCandidate(text, formatName, null, false);
        }
      );
      zxingControlsRef.current = controls;
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Camera unavailable. Ensure camera permission is allowed (HTTPS or localhost required)."
      );
    }
  }, [handleCandidate]);

  useEffect(() => {
    if (!open) {
      stopAll();
      setError(null);
      setFallbackActive(false);
      return;
    }

    let cancelled = false;

    const startOpenCVCamera = async () => {
      try {
        setError(null);
        setFallbackActive(false);
        if (!navigator.mediaDevices?.getUserMedia) {
          setError(
            "Camera API unavailable. Camera access requires HTTPS or http://localhost."
          );
          return;
        }
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" } },
          audio: false,
        });
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        streamRef.current = stream;

        const videoTrack = stream.getVideoTracks()[0];
        if (videoTrack && typeof videoTrack.getCapabilities === "function") {
          const caps = videoTrack.getCapabilities() as { torch?: boolean };
          setTorchSupported(Boolean(caps.torch));
        }

        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play();
        }

        // Capture cropped framing region every ~250 ms; skip frame if previous request in flight.
        timerRef.current = window.setInterval(() => {
          if (cancelled || inFlightRef.current || !videoRef.current) return;
          const video = videoRef.current;
          if (video.readyState < 2 || video.videoWidth === 0 || video.videoHeight === 0) {
            return;
          }

          const cropW = Math.round(video.videoWidth * 0.8);
          const cropH = Math.round(video.videoHeight * 0.45);
          const sx = Math.round((video.videoWidth - cropW) / 2);
          const sy = Math.round((video.videoHeight - cropH) / 2);

          const scale = cropW > MAX_FRAME_WIDTH ? MAX_FRAME_WIDTH / cropW : 1;
          const outW = Math.max(1, Math.round(cropW * scale));
          const outH = Math.max(1, Math.round(cropH * scale));

          const canvas = canvasRef.current ?? document.createElement("canvas");
          canvasRef.current = canvas;
          canvas.width = outW;
          canvas.height = outH;
          const ctx = canvas.getContext("2d");
          if (!ctx) return;
          ctx.drawImage(video, sx, sy, cropW, cropH, 0, 0, outW, outH);

          inFlightRef.current = true;
          canvas.toBlob(
            async (blob) => {
              try {
                if (!blob || cancelled) return;
                const result = await scanBarcodeImage(blob, lookup);
                if (result.codes.length > 0) {
                  handleCandidate(
                    result.codes[0].code,
                    result.codes[0].barcode_type,
                    result.product ?? null,
                    false
                  );
                } else {
                  frameTrackerRef.current.reset();
                  setConfirmHint(null);
                }
              } catch (err: unknown) {
                if (cancelled) return;
                const axiosErr = err as {
                  response?: { status?: number; data?: { fallback?: string } };
                };
                if (
                  !axiosErr.response ||
                  axiosErr.response.status === 503 ||
                  axiosErr.response.data?.fallback === "zxing"
                ) {
                  void startZxingFallback();
                }
              } finally {
                inFlightRef.current = false;
              }
            },
            "image/jpeg",
            0.8
          );
        }, CAPTURE_INTERVAL_MS);
      } catch (err) {
        if (!cancelled) {
          const msg =
            err instanceof DOMException && err.name === "NotAllowedError"
              ? "Camera permission denied. Allow camera access in your browser (HTTPS or localhost required) or use a USB scanner."
              : err instanceof Error
                ? `${err.message} (Camera requires HTTPS or localhost.)`
                : "Could not access camera. Check browser permissions or use a USB scanner.";
          setError(msg);
        }
      }
    };

    void startOpenCVCamera();

    return () => {
      cancelled = true;
      stopAll();
    };
  }, [open, lookup, handleCandidate, startZxingFallback, stopAll]);

  const toggleTorch = async () => {
    const track = streamRef.current?.getVideoTracks()[0];
    if (!track) return;
    try {
      const next = !torchOn;
      await track.applyConstraints({
        advanced: [{ torch: next } as MediaTrackConstraintSet],
      });
      setTorchOn(next);
    } catch {
      toast.error("Torch is not available on this device.");
    }
  };

  const handlePhotoUpload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setUploadingPhoto(true);
    try {
      const res = await scanBarcodeImage(file, lookup);
      if (res.codes.length === 0) {
        playTone("error");
        toast.error(
          "Could not read a valid barcode from that photo. Try a sharper, well-lit image."
        );
      } else {
        handleCandidate(
          res.codes[0].code,
          res.codes[0].barcode_type,
          res.product ?? null,
          true // Single uploaded photo bypasses consecutive-frame requirement
        );
      }
    } catch (err) {
      toast.error(extractApiError(err, "Failed to scan photo."));
    } finally {
      setUploadingPhoto(false);
      event.target.value = "";
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="kv-surface border-[var(--kv-hairline)] sm:max-w-md">
        <DialogHeader>
          <div className="flex items-center justify-between gap-2 pr-6">
            <DialogTitle className="kv-display text-2xl text-[var(--kv-ink)]">
              Camera Barcode Scanner
            </DialogTitle>
            {fallbackActive && (
              <span className="kv-mono rounded-full border border-[var(--kv-cobalt)] bg-[var(--kv-wash)] px-2.5 py-0.5 text-[9px] text-[var(--kv-cobalt)]">
                Fallback scanner
              </span>
            )}
          </div>
          <DialogDescription className="text-[var(--kv-muted-1)]">
            Align the barcode inside the frame. Requires 2 matching reads and valid check digit.
          </DialogDescription>
        </DialogHeader>

        {error ? (
          <div className="flex flex-col items-center gap-3 border border-[var(--kv-hairline)] bg-[var(--kv-wash)] p-6 text-center text-sm text-[var(--kv-ink)]">
            <CameraOff className="h-6 w-6 text-[var(--kv-cobalt)]" />
            <p>{error}</p>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="relative overflow-hidden border border-[var(--kv-hairline)] bg-black aspect-video">
              <video
                ref={videoRef}
                className="h-full w-full object-cover"
                muted
                playsInline
              />
              {/* Clear framing box */}
              <div className="pointer-events-none absolute inset-x-[10%] inset-y-[27%] border-2 border-[var(--kv-cobalt)] rounded-sm">
                <div className="absolute inset-x-0 top-1/2 h-0.5 -translate-y-1/2 bg-[var(--kv-cobalt)] opacity-80" />
              </div>
              {torchSupported && (
                <button
                  type="button"
                  onClick={() => void toggleTorch()}
                  className="absolute right-2 top-2 inline-flex h-8 w-8 items-center justify-center rounded-full bg-black/60 text-white hover:bg-black/80 cursor-pointer"
                  aria-label="Toggle flashlight"
                >
                  {torchOn ? (
                    <FlashlightOff className="h-4 w-4" />
                  ) : (
                    <Flashlight className="h-4 w-4" />
                  )}
                </button>
              )}
            </div>
            {confirmHint && (
              <p className="kv-mono text-center text-[10px] text-[var(--kv-cobalt)]">
                {confirmHint}
              </p>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <label className="kv-btn-secondary !px-3.5 !py-2 !text-[10px] cursor-pointer">
            <Upload className="h-3.5 w-3.5" />
            {uploadingPhoto ? "Scanning..." : "Scan from photo"}
            <input
              type="file"
              accept="image/jpeg,image/png"
              className="hidden"
              disabled={uploadingPhoto}
              onChange={(e) => void handlePhotoUpload(e)}
            />
          </label>

          <button
            type="button"
            className="kv-btn-secondary !px-4 !py-2 !text-[10px]"
            onClick={() => onOpenChange(false)}
          >
            Close
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
