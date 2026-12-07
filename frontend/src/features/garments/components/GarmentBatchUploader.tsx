'use client';

import { useRef, useState, type JSX } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Card, CardContent } from '@/components/ui/card';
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
 * (wardrobe-flow/spec.md — "Subida por lote con techo de concurrencia"). Each item tracks
 * its own state independently, so one failure never hides or blocks the rest of the batch.
 *
 * Renders from `allFiles` (every file ever dropped, kept for the component's lifetime), not
 * from `queue.active` — a file leaving `active` only means it freed its concurrency slot, it
 * does NOT mean its card should disappear. Only files still in `queue.queued` render as the
 * lightweight waiting placeholder; everything else (currently uploading, or already
 * settled/reviewed/confirmed) renders its own `GarmentAnalysisResult`, which owns that state.
 */
export function GarmentBatchUploader(): JSX.Element {
  const queryClient = useQueryClient();
  const queue = useUploadQueue();
  const [allFiles, setAllFiles] = useState<File[]>([]);
  const getKey = useFileKeys();

  const handleFilesSelected = (files: File[]): void => {
    setAllFiles(prev => [...prev, ...files]);
    queue.enqueue(files);
  };

  const handleConfirmed = (_garment: GarmentUploadResponse): void => {
    void queryClient.invalidateQueries({ queryKey: ['garments-list'] });
    void queryClient.invalidateQueries({ queryKey: ['wardrobe', 'analytics'] });
  };

  return (
    <div className="h-full flex flex-col space-y-6">
      <GarmentDropzone
        onFilesSelected={handleFilesSelected}
        className={allFiles.length === 0 ? 'h-full flex-1' : undefined}
      />
      {allFiles.length > 0 ? (
        <div
          className={
            allFiles.length === 1
              ? 'grid grid-cols-1 max-w-md gap-4'
              : 'grid grid-cols-1 gap-4 sm:grid-cols-2'
          }
        >
          {allFiles.map(file => {
            const queuePosition = queue.queued.indexOf(file);
            return queuePosition === -1 ? (
              <GarmentAnalysisResult
                key={getKey(file)}
                file={file}
                onConfirmed={handleConfirmed}
                onSettled={() => queue.settle(file)}
              />
            ) : (
              <QueuedPlaceholder key={getKey(file)} position={queuePosition + 1} />
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
