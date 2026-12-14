'use client';

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, Eraser, Loader2, Paintbrush, RotateCcw, X } from 'lucide-react';
import { fetchGarmentCutout } from '@/features/garments/api/updateGarment';

interface GarmentMaskEditorModalProps {
  isOpen: boolean;
  imageUrl: string;
  garmentId?: string;
  onClose: () => void;
  onSave: (adjustedDataUrl: string) => void;
}

interface Point {
  x: number;
  y: number;
}

const MAX_EDITOR_DIMENSION = 1280;

export function GarmentMaskEditorModal({
  isOpen,
  imageUrl,
  garmentId,
  onClose,
  onSave,
}: GarmentMaskEditorModalProps): React.JSX.Element | null {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const originalImageRef = useRef<HTMLImageElement | null>(null);
  const isDrawingRef = useRef<boolean>(false);
  const lastPointRef = useRef<Point | null>(null);

  const [tool, setTool] = useState<'eraser' | 'restore'>('eraser');
  const [brushSize, setBrushSize] = useState<number>(22);
  const [loadedKey, setLoadedKey] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [retrySeed, setRetrySeed] = useState<number>(0);

  const activeKey = isOpen ? `${imageUrl}::${garmentId ?? ''}::${retrySeed}` : '';
  const isLoading = isOpen && loadedKey !== activeKey && loadError === null;

  const drawOriginalToCanvas = useCallback(() => {
    const canvas = canvasRef.current;
    const img = originalImageRef.current;
    if (!canvas || !img) return;

    const rawW = img.naturalWidth || 500;
    const rawH = img.naturalHeight || 500;
    const maxSide = Math.max(rawW, rawH);
    const scale = maxSide > MAX_EDITOR_DIMENSION ? MAX_EDITOR_DIMENSION / maxSide : 1;

    canvas.width = Math.max(1, Math.round(rawW * scale));
    canvas.height = Math.max(1, Math.round(rawH * scale));
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  }, []);

  useEffect(() => {
    if (!isOpen || !imageUrl) return;

    let cancelled = false;
    let objectUrl: string | null = null;
    const controller = new AbortController();
    const img = new Image();
    let triedProxyFallback = false;

    const loadViaAuthenticatedCutout = (): void => {
      if (!garmentId || triedProxyFallback) {
        if (!cancelled) {
          setLoadError('No se pudo cargar el recorte para editar.');
        }
        return;
      }
      triedProxyFallback = true;
      void fetchGarmentCutout(garmentId, controller.signal)
        .then(blob => {
          if (cancelled) return;
          objectUrl = URL.createObjectURL(blob);
          img.removeAttribute('crossOrigin');
          img.src = objectUrl;
        })
        .catch(() => {
          if (!cancelled) {
            setLoadError('No se pudo cargar el recorte para editar.');
          }
        });
    };

    img.onload = () => {
      if (cancelled) return;
      originalImageRef.current = img;
      drawOriginalToCanvas();
      setLoadError(null);
      setLoadedKey(activeKey);
    };

    img.onerror = () => {
      if (cancelled) return;
      loadViaAuthenticatedCutout();
    };

    const isInlineOrLocal = imageUrl.startsWith('data:') || imageUrl.startsWith('blob:');
    if (!isInlineOrLocal) {
      img.crossOrigin = 'anonymous';
    }
    img.src = imageUrl;

    return () => {
      cancelled = true;
      controller.abort();
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [activeKey, drawOriginalToCanvas, garmentId, imageUrl, isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  function getCoords(e: React.PointerEvent<HTMLCanvasElement>): Point {
    const canvas = canvasRef.current;
    if (!canvas) return { x: 0, y: 0 };
    const rect = canvas.getBoundingClientRect();
    const scaleX = rect.width > 0 ? canvas.width / rect.width : 1;
    const scaleY = rect.height > 0 ? canvas.height / rect.height : 1;
    return {
      x: (e.clientX - rect.left) * scaleX,
      y: (e.clientY - rect.top) * scaleY,
    };
  }

  function paintStroke(from: Point, to: Point): void {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const scaledBrush = Math.max(4, brushSize * (canvas.width / 500));

    if (tool === 'eraser') {
      ctx.save();
      ctx.globalCompositeOperation = 'destination-out';
      ctx.strokeStyle = 'rgba(0,0,0,1)';
      ctx.lineWidth = scaledBrush;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      ctx.moveTo(from.x, from.y);
      ctx.lineTo(to.x, to.y);
      ctx.stroke();
      ctx.restore();
      return;
    }

    const originalImg = originalImageRef.current;
    if (!originalImg) return;
    ctx.save();
    ctx.globalCompositeOperation = 'source-over';
    ctx.beginPath();
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const dist = Math.hypot(dx, dy);
    const step = Math.max(2, scaledBrush / 4);
    const steps = Math.max(1, Math.ceil(dist / step));
    const radius = scaledBrush / 2;
    for (let i = 0; i <= steps; i += 1) {
      const t = i / steps;
      const cx = from.x + dx * t;
      const cy = from.y + dy * t;
      ctx.moveTo(cx + radius, cy);
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    }
    ctx.clip();
    ctx.drawImage(originalImg, 0, 0, canvas.width, canvas.height);
    ctx.restore();
  }

  function handlePointerDown(e: React.PointerEvent<HTMLCanvasElement>): void {
    if (isLoading || loadError) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const pt = getCoords(e);
    isDrawingRef.current = true;
    lastPointRef.current = pt;
    paintStroke(pt, pt);
  }

  function handlePointerMove(e: React.PointerEvent<HTMLCanvasElement>): void {
    if (!isDrawingRef.current) return;
    const next = getCoords(e);
    const prev = lastPointRef.current ?? next;
    paintStroke(prev, next);
    lastPointRef.current = next;
  }

  function handlePointerStop(e: React.PointerEvent<HTMLCanvasElement>): void {
    if (isDrawingRef.current && e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    isDrawingRef.current = false;
    lastPointRef.current = null;
  }

  function handleSave(): void {
    const canvas = canvasRef.current;
    if (!canvas || isLoading || loadError) return;
    const dataUrl = canvas.toDataURL('image/png');
    onSave(dataUrl);
    onClose();
  }

  if (!isOpen || typeof document === 'undefined') return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="mask-editor-title"
      onClick={onClose}
    >
      <div
        className="relative flex max-h-[92vh] w-full max-w-2xl flex-col rounded-3xl border border-border bg-background p-5 sm:p-6 shadow-2xl"
        onClick={e => e.stopPropagation()}
      >
        {/* Encabezado */}
        <div className="flex items-start justify-between gap-4 border-b border-border/50 pb-3">
          <div className="min-w-0">
            <h3 id="mask-editor-title" className="text-base font-bold text-foreground">
              Ajustar bordes de recorte
            </h3>
            <p className="mt-0.5 text-xs text-muted-foreground">
              Pasa el borrador para quitar restos de fondo o usa restaurar para recuperar bordes.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="shrink-0 rounded-full p-1.5 text-muted-foreground hover:bg-muted transition"
            aria-label="Cerrar editor"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Barra de herramientas */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/40 py-3 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setTool('eraser')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                tool === 'eraser'
                  ? 'bg-accent text-accent-foreground shadow-2xs'
                  : 'bg-muted text-foreground hover:bg-muted/80'
              }`}
            >
              <Eraser className="h-3.5 w-3.5" />
              <span>Borrador</span>
            </button>
            <button
              type="button"
              onClick={() => setTool('restore')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                tool === 'restore'
                  ? 'bg-accent text-accent-foreground shadow-2xs'
                  : 'bg-muted text-foreground hover:bg-muted/80'
              }`}
            >
              <Paintbrush className="h-3.5 w-3.5" />
              <span>Restaurar</span>
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2">
              <span className="text-[11px] text-muted-foreground">Tamaño:</span>
              <input
                type="range"
                min={5}
                max={60}
                value={brushSize}
                onChange={e => setBrushSize(Number(e.target.value))}
                className="h-1.5 w-24 accent-accent cursor-pointer"
              />
              <span className="w-9 font-mono text-[11px] text-muted-foreground">{brushSize}px</span>
            </label>

            <button
              type="button"
              onClick={drawOriginalToCanvas}
              disabled={isLoading || Boolean(loadError)}
              className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40 transition"
              title="Revertir cambios"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>Revertir</span>
            </button>
          </div>
        </div>

        {/* Área del lienzo Canvas */}
        <div className="relative my-4 flex min-h-[260px] flex-1 items-center justify-center overflow-hidden rounded-2xl border border-border/80 bg-garment-studio p-3">
          <canvas
            ref={canvasRef}
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerStop}
            onPointerCancel={handlePointerStop}
            className="max-h-[52vh] max-w-full touch-none cursor-crosshair rounded-lg object-contain"
          />
          {isLoading ? (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-garment-studio/90 text-xs font-medium text-neutral-700">
              <Loader2 className="h-5 w-5 animate-spin text-neutral-700" />
              <span>Cargando recorte...</span>
            </div>
          ) : null}
          {loadError ? (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-garment-studio/95 p-4 text-center">
              <p className="text-xs font-medium text-neutral-700">{loadError}</p>
              <button
                type="button"
                onClick={() => {
                  setLoadError(null);
                  setLoadedKey(null);
                  setRetrySeed(s => s + 1);
                }}
                className="rounded-full border border-neutral-300 bg-white px-4 py-1.5 text-xs font-semibold text-neutral-800 hover:bg-neutral-100 transition"
              >
                Reintentar
              </button>
            </div>
          ) : null}
        </div>

        {/* Acciones */}
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border/50 pt-3">
          <button
            type="button"
            onClick={onClose}
            className="rounded-full border border-border px-4 py-2 text-xs font-semibold text-foreground hover:bg-muted transition"
          >
            Cancelar
          </button>
          <button
            type="button"
            onClick={handleSave}
            disabled={isLoading || Boolean(loadError)}
            className="inline-flex items-center gap-1.5 rounded-full bg-accent px-5 py-2 text-xs font-bold text-accent-foreground hover:bg-accent/90 disabled:opacity-50 transition shadow-xs"
          >
            <Check className="h-4 w-4" />
            <span>Guardar recorte</span>
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}
