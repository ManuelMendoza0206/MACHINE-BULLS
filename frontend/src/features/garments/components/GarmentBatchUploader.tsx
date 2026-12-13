'use client';

import { useRef, useState, type DragEvent, type JSX } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Plus, RotateCcw } from 'lucide-react';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { GarmentDropzone } from '@/features/garments/components/GarmentDropzone';
import { GarmentAnalysisResult } from '@/features/garments/components/GarmentAnalysisResult';
import { useUploadQueue } from '@/features/garments/hooks/useUploadQueue';
import type { GarmentUploadResponse } from '@/schemas/api/garments';

let nextFileKey = 0;

/** Stable React keys for `File` objects, which have no natural id of their own. */
function useFileKeys(): (file: File) => number {
  const map = useRef(new WeakMap<File, number>());
  return (file: File): number => {
    let key = map.current.get(file);
    if (key === undefined) {
      key = nextFileKey++;
      map.current.set(file, key);
    }
    return key;
  };
}

function toImageFiles(list: FileList | null): File[] {
  if (!list) return [];
  return Array.from(list).filter(f => f.type.startsWith('image/'));
}

function QueuedPlaceholder({ position }: { position: number }): JSX.Element {
  return (
    <Card className="rounded-2xl border border-border/80 bg-background/80 shadow-xs">
      <CardContent className="flex h-40 items-center justify-center p-4 text-center text-sm text-muted-foreground">
        En cola, posición {position}
      </CardContent>
    </Card>
  );
}

/**
 * Drives the batch upload: dropzone feeds `useUploadQueue`, which caps how many
 * `GarmentAnalysisResult` instances run `detectBlur → useUploadGarment` at once
 * (wardrobe-flow/spec.md — "Subida por lote con techo de concurrencia"). Once files
 * are dropped, the dropzone seamlessly transitions into the in-place review stage so
 * the user doesn't have to scroll past an empty dropzone to confirm or adjust cutouts.
 */
export function GarmentBatchUploader(): JSX.Element {
  const queryClient = useQueryClient();
  const queue = useUploadQueue();
  const [allFiles, setAllFiles] = useState<File[]>([]);
  const [isDragOver, setIsDragOver] = useState(false);
  const addMoreInputRef = useRef<HTMLInputElement>(null);
  const getKey = useFileKeys();

  const handleFilesSelected = (files: File[]): void => {
    setAllFiles(prev => [...prev, ...files]);
    queue.enqueue(files);
  };

  const handleConfirmed = (_garment: GarmentUploadResponse): void => {
    void queryClient.invalidateQueries({ queryKey: ['garments-list'] });
    void queryClient.invalidateQueries({ queryKey: ['garments'] });
    void queryClient.invalidateQueries({ queryKey: ['capsule'] });
    void queryClient.invalidateQueries({ queryKey: ['capsule-catalog'] });
    void queryClient.invalidateQueries({ queryKey: ['wardrobe', 'analytics'] });
  };

  const handleDropMore = (e: DragEvent<HTMLDivElement>): void => {
    e.preventDefault();
    setIsDragOver(false);
    const files = toImageFiles(e.dataTransfer.files);
    if (files.length > 0) {
      handleFilesSelected(files);
    }
  };

  const isBusy = queue.active.length > 0 || queue.queued.length > 0;

  if (allFiles.length === 0) {
    return (
      <div className="h-full flex flex-col">
        <GarmentDropzone onFilesSelected={handleFilesSelected} className="h-full flex-1" />
      </div>
    );
  }

  return (
    <div
      onDragOver={e => {
        e.preventDefault();
        setIsDragOver(true);
      }}
      onDragLeave={() => setIsDragOver(false)}
      onDrop={handleDropMore}
      className={`h-full flex flex-col gap-4 rounded-3xl border bg-background/70 backdrop-blur-sm p-4 sm:p-5 shadow-sm transition-colors ${
        isDragOver ? 'border-accent bg-accent/5' : 'border-border/80'
      }`}
    >
      {/* Cabecera inline que reemplaza a la zona de arrastre */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/60 pb-3">
        <div>
          <p className="text-sm font-bold tracking-tight text-foreground">
            {allFiles.length === 1
              ? 'Revisión de prenda'
              : `Revisión de prendas (${allFiles.length})`}
          </p>
          <p className="text-xs text-muted-foreground">
            Revisa recorte, categoría y posición antes de confirmar. También puedes arrastrar más
            fotos aquí.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => addMoreInputRef.current?.click()}
            className="gap-1.5 rounded-full"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Agregar más</span>
          </Button>
          {!isBusy ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setAllFiles([])}
              className="gap-1.5 rounded-full text-muted-foreground hover:text-foreground"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>Limpiar</span>
            </Button>
          ) : null}
          <input
            ref={addMoreInputRef}
            type="file"
            accept="image/*"
            multiple
            className="sr-only"
            aria-label="Seleccionar fotos de prendas"
            onChange={e => {
              const files = toImageFiles(e.target.files);
              if (files.length > 0) handleFilesSelected(files);
              e.target.value = '';
            }}
          />
        </div>
      </div>

      {/* Área de revisión en el mismo lugar de la dropzone */}
      <div
        className={
          allFiles.length === 1
            ? 'flex-1 flex flex-col justify-center'
            : 'grid grid-cols-1 gap-4 sm:grid-cols-2'
        }
      >
        {allFiles.map(file => {
          const queuePosition = queue.queued.indexOf(file);
          return queuePosition === -1 ? (
            <GarmentAnalysisResult
              key={getKey(file)}
              file={file}
              layout={allFiles.length === 1 ? 'horizontal' : 'vertical'}
              onConfirmed={handleConfirmed}
              onSettled={() => queue.settle(file)}
            />
          ) : (
            <QueuedPlaceholder key={getKey(file)} position={queuePosition + 1} />
          );
        })}
      </div>
    </div>
  );
}
