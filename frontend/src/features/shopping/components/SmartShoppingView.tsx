'use client';

import { useEffect, useState, useRef, type JSX, type ChangeEvent, type DragEvent } from 'react';
import { useRouter } from 'next/navigation';
import {
  UploadCloud,
  ShoppingBag,
  Sparkles,
  AlertTriangle,
  CheckCircle2,
  ArrowRight,
  Check,
  Loader2,
  Layers,
  RotateCcw,
  RotateCw,
  Camera,
} from 'lucide-react';
import { BentoCard, Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import { toast } from '@/components/ui/sonner';
import { cn } from '@/lib/utils/cn';
import { evaluateCandidateGarment } from '../api/evaluateCandidateGarment';
import { adoptCandidateGarment } from '../api/adoptCandidateGarment';
import { rotateImageFile } from '@/lib/vision/transformImage';
import type { SmartShoppingEvaluateResponse } from '@/schemas/api/shopping';

const TRYON_COMPATIBLE_POSITIONS = new Set(['top', 'bottom', 'dress', 'outerwear']);

export function SmartShoppingView(): JSX.Element {
  const router = useRouter();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [evaluation, setEvaluation] = useState<SmartShoppingEvaluateResponse | null>(null);
  const [isAdopted, setIsAdopted] = useState<boolean>(false);
  const [isAdopting, setIsAdopting] = useState<boolean>(false);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [pendingPreviewUrl, setPendingPreviewUrl] = useState<string | null>(null);
  const [isRotating, setIsRotating] = useState<boolean>(false);
  const [isDragging, setIsDragging] = useState<boolean>(false);

  useEffect(() => {
    return () => {
      if (pendingPreviewUrl) URL.revokeObjectURL(pendingPreviewUrl);
    };
  }, [pendingPreviewUrl]);

  const selectFile = (file: File): void => {
    if (pendingPreviewUrl) URL.revokeObjectURL(pendingPreviewUrl);
    setError(null);
    setEvaluation(null);
    setIsAdopted(false);
    setPendingFile(file);
    setPendingPreviewUrl(URL.createObjectURL(file));
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>): void => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    selectFile(file);
  };

  const handleDragOver = (e: DragEvent<HTMLDivElement>): void => {
    e.preventDefault();
    if (!isDragging) setIsDragging(true);
  };

  const handleDragLeave = (e: DragEvent<HTMLDivElement>): void => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>): void => {
    e.preventDefault();
    setIsDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (!file || !file.type.startsWith('image/')) return;
    selectFile(file);
  };

  const handleRotatePending = async (deltaDegrees: number): Promise<void> => {
    if (!pendingFile || isRotating || isLoading) return;
    setIsRotating(true);
    setError(null);
    try {
      const rotated = await rotateImageFile(pendingFile, deltaDegrees);
      if (pendingPreviewUrl) URL.revokeObjectURL(pendingPreviewUrl);
      setPendingFile(rotated);
      setPendingPreviewUrl(URL.createObjectURL(rotated));
    } catch {
      const msg = 'No pudimos rotar la imagen. Intenta de nuevo.';
      setError(msg);
      toast.error(msg);
    } finally {
      setIsRotating(false);
    }
  };

  const handleAnalyzePending = async (): Promise<void> => {
    if (!pendingFile || isLoading || isRotating) return;
    setIsLoading(true);
    setError(null);
    setEvaluation(null);
    setIsAdopted(false);

    try {
      const res = await evaluateCandidateGarment(pendingFile);
      setEvaluation(res);
      if (pendingPreviewUrl) URL.revokeObjectURL(pendingPreviewUrl);
      setPendingFile(null);
      setPendingPreviewUrl(null);
    } catch (err: unknown) {
      const msg =
        err instanceof Error
          ? err.message
          : 'Ocurrió un error al analizar la prenda. Intenta con otra imagen.';
      setError(msg);
      toast.error(msg);
    } finally {
      setIsLoading(false);
    }
  };

  const handleAdopt = async () => {
    if (!evaluation) return;
    setIsAdopting(true);
    setError(null);
    try {
      await adoptCandidateGarment(evaluation.candidate_garment.garment_id);
      setIsAdopted(true);
      toast.success('Prenda agregada a tu armario.');
    } catch {
      const msg = 'No se pudo añadir la prenda al armario. Intenta de nuevo.';
      setError(msg);
      toast.error(msg);
    } finally {
      setIsAdopting(false);
    }
  };

  return (
    <div className="min-h-full h-full pb-20 pt-4 px-4 sm:px-6 lg:px-8 max-w-[1440px] mx-auto space-y-6 sm:space-y-8">
      {/* Bento Header */}
      <section
        aria-label="Cabecera de Asistente de compra"
        className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch"
      >
        <BentoCard className="lg:col-span-12 p-6 sm:p-8 rounded-3xl justify-between border-border/80 bg-background/85 shadow-sm">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge
                  variant="outline"
                  className="rounded-full border-border/80 bg-muted/50 px-3 py-0.5 text-xs font-medium text-foreground"
                >
                  Antes de comprar
                </Badge>
                <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/10 px-2.5 py-0.5 text-[11px] font-medium text-accent border border-accent/20">
                  <ShoppingBag className="h-3 w-3" aria-hidden="true" />
                  Antes de pasar por caja
                </span>
              </div>
              <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight text-foreground">
                Asistente de compra
              </h1>
              <p className="text-sm sm:text-base text-muted-foreground leading-relaxed max-w-2xl text-pretty">
                Sube una foto de la prenda que estás pensando comprar. Te decimos si ya tienes algo
                parecido en tu armario y cuántas combinaciones nuevas puedes armar con ella.
              </p>
            </div>

            <Button
              type="button"
              variant="outline"
              onClick={() => fileInputRef.current?.click()}
              disabled={isLoading}
              className="rounded-full shadow-xs gap-2 shrink-0 self-start sm:self-center"
            >
              <UploadCloud className="h-4 w-4" aria-hidden="true" />
              <span>{evaluation ? 'Analizar otra prenda' : 'Subir foto de tienda'}</span>
            </Button>
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={handleFileChange}
            />
          </div>
        </BentoCard>
      </section>

      {/* Zona de Drop / Carga inicial en Bento */}
      {!evaluation && !isLoading && !pendingFile && (
        <section
          aria-label="Subir prenda candidata"
          className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch"
        >
          <BentoCard
            onClick={() => fileInputRef.current?.click()}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
            className={cn(
              'lg:col-span-8 p-8 sm:p-12 rounded-3xl border-dashed border-2 transition-all cursor-pointer items-center justify-center text-center gap-4 bg-background/85 shadow-sm',
              isDragging
                ? 'border-accent bg-accent/5 scale-[0.99]'
                : 'border-border/80 hover:border-accent/60'
            )}
          >
            <div className="h-16 w-16 rounded-2xl bg-accent/10 flex items-center justify-center text-accent">
              <ShoppingBag className="h-8 w-8" aria-hidden="true" />
            </div>
            <div className="space-y-1.5">
              <h2 className="text-lg sm:text-xl font-bold tracking-tight text-foreground">
                Haz clic para seleccionar o arrastra la foto de la prenda
              </h2>
              <p className="text-xs sm:text-sm text-muted-foreground max-w-md mx-auto">
                Sirven fotos del probador de la tienda o capturas de cualquier tienda online.
              </p>
            </div>
            <Button
              type="button"
              size="sm"
              onClick={e => {
                e.stopPropagation();
                fileInputRef.current?.click();
              }}
              className="rounded-full mt-1"
            >
              Elegir imagen
            </Button>
          </BentoCard>

          <BentoCard className="lg:col-span-4 p-6 sm:p-7 rounded-3xl border-border/80 bg-background/85 shadow-sm justify-between">
            <div className="space-y-4">
              <div className="flex items-center gap-2 text-foreground font-semibold pb-3 border-b border-border/60">
                <Camera className="h-4 w-4 text-accent" aria-hidden="true" />
                <h2 className="text-base font-bold tracking-tight">
                  Qué analizamos antes de comprar
                </h2>
              </div>
              <ul className="space-y-3 text-xs text-muted-foreground leading-relaxed">
                <li className="flex items-start gap-2.5">
                  <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0 mt-0.5" />
                  <span>Detectamos si ya tienes una prenda parecida para evitar repetidos.</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0 mt-0.5" />
                  <span>Calculamos con cuántas piezas de tu armario actual combina bien.</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0 mt-0.5" />
                  <span>Armamos combinaciones reales listas para ver en el probador virtual.</span>
                </li>
              </ul>
            </div>
            <div className="pt-4 mt-4 border-t border-border/50 text-[11px] text-muted-foreground">
              Solo se guarda en tu armario si decides agregarla después del análisis.
            </div>
          </BentoCard>
        </section>
      )}

      {/* Previsualización y ajuste de orientación */}
      {!evaluation && !isLoading && pendingFile && pendingPreviewUrl && (
        <BentoCard className="p-6 sm:p-8 rounded-3xl border-border/80 bg-background/85 shadow-sm">
          <div className="flex flex-col sm:flex-row items-center gap-6">
            <div className="aspect-square w-full max-w-[240px] rounded-2xl overflow-hidden bg-garment-studio border border-border/60 shrink-0">
              {/* eslint-disable-next-line @next/next/no-img-element -- vista previa local */}
              <img
                src={pendingPreviewUrl}
                alt="Vista previa de la prenda por analizar"
                className="w-full h-full object-contain p-2"
              />
            </div>
            <div className="flex-1 space-y-4 text-center sm:text-left">
              <div className="space-y-1.5">
                <h2 className="text-lg sm:text-xl font-bold tracking-tight text-foreground">
                  Revisa la orientación de la prenda
                </h2>
                <p className="text-xs sm:text-sm text-muted-foreground max-w-lg">
                  Si la foto quedó girada o volteada, rótala antes de enviarla al análisis.
                </p>
              </div>
              <div className="flex flex-wrap items-center justify-center sm:justify-start gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={isRotating}
                  onClick={() => void handleRotatePending(-90)}
                  aria-label="Rotar prenda 90 grados a la izquierda"
                  className="rounded-full gap-1.5"
                >
                  <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Rotar -90°</span>
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={isRotating}
                  onClick={() => void handleRotatePending(90)}
                  aria-label="Rotar prenda 90 grados a la derecha"
                  className="rounded-full gap-1.5"
                >
                  <RotateCw className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Rotar +90°</span>
                </Button>
              </div>
              <div className="flex flex-wrap items-center justify-center sm:justify-start gap-2 pt-1">
                <Button
                  type="button"
                  disabled={isRotating}
                  onClick={() => void handleAnalyzePending()}
                  className="rounded-full gap-2"
                >
                  <Sparkles className="h-4 w-4" aria-hidden="true" />
                  <span>Analizar prenda</span>
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  disabled={isRotating}
                  onClick={() => fileInputRef.current?.click()}
                  className="rounded-full"
                >
                  Cambiar imagen
                </Button>
              </div>
            </div>
          </div>
        </BentoCard>
      )}

      {/* Estado de carga */}
      {isLoading && (
        <BentoCard className="p-12 rounded-3xl border-border/80 bg-background/85 shadow-sm text-center flex flex-col items-center justify-center gap-4">
          <Loader2 className="h-10 w-10 text-accent animate-spin" aria-hidden="true" />
          <div className="space-y-1">
            <h2 className="text-base font-bold text-foreground">
              Revisando cómo va con tu armario...
            </h2>
            <p className="text-xs text-muted-foreground">
              Buscamos prendas parecidas que ya tengas y posibles conjuntos nuevos.
            </p>
          </div>
        </BentoCard>
      )}

      {/* Mensaje de error */}
      {error && (
        <div
          role="alert"
          className="p-4 rounded-2xl bg-destructive/10 border border-destructive/20 text-destructive text-sm flex items-center gap-3"
        >
          <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {/* Resultados del análisis */}
      {evaluation && (
        <div className="space-y-8">
          {/* Tarjeta de dictamen principal */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
            {/* Foto de la prenda candidata */}
            <BentoCard className="p-6 sm:p-7 rounded-3xl border-border/80 bg-background/85 shadow-sm flex flex-col items-center justify-between text-center gap-4 lg:col-span-4">
              <div className="w-full">
                <span className="text-xs text-muted-foreground uppercase tracking-wider block mb-2 font-medium">
                  Prenda que quieres comprar
                </span>
                <div className="aspect-square w-full rounded-2xl overflow-hidden bg-garment-studio border border-border/50 relative">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={evaluation.candidate_garment.processed_image_url}
                    alt={evaluation.candidate_garment.category}
                    className="w-full h-full object-contain p-2"
                  />
                </div>
              </div>
              <div className="space-y-1">
                <h2 className="font-bold capitalize text-foreground text-base">
                  {evaluation.candidate_garment.category}
                </h2>
                <p className="text-xs text-muted-foreground capitalize">
                  Estética {evaluation.candidate_garment.top_aesthetics?.[0]?.aesthetic ?? 'casual'}
                </p>
              </div>

              <div className="w-full space-y-2.5">
                <Button
                  type="button"
                  onClick={handleAdopt}
                  disabled={isAdopted || isAdopting}
                  className="w-full rounded-full gap-2"
                  variant={isAdopted ? 'secondary' : 'default'}
                >
                  {isAdopted ? (
                    <>
                      <Check className="h-4 w-4 text-emerald-600" aria-hidden="true" />
                      <span>En tu armario</span>
                    </>
                  ) : isAdopting ? (
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  ) : (
                    <>
                      <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                      <span>Agregar a mi armario</span>
                    </>
                  )}
                </Button>

                {(evaluation.potential_outfits?.[0] ||
                  TRYON_COMPATIBLE_POSITIONS.has(evaluation.candidate_garment.position ?? '')) && (
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                      const firstOutfit = evaluation.potential_outfits?.[0];
                      if (firstOutfit) {
                        router.push(`/try-on?outfit=${encodeURIComponent(firstOutfit.outfit_id)}`);
                      } else {
                        const pos = evaluation.candidate_garment.position ?? 'top';
                        router.push(
                          `/try-on?garment=${encodeURIComponent(evaluation.candidate_garment.garment_id)}&position=${encodeURIComponent(pos)}&image=${encodeURIComponent(evaluation.candidate_garment.processed_image_url)}`
                        );
                      }
                    }}
                    className="w-full rounded-full gap-2 text-xs border-accent/40 text-accent hover:bg-accent/10"
                  >
                    <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Probar cómo me queda puesta</span>
                  </Button>
                )}
              </div>
            </BentoCard>

            {/* Diagnóstico y Métricas */}
            <div className="lg:col-span-8 flex flex-col justify-between gap-6">
              {/* Alerta de Redundancia */}
              <Card
                className={cn(
                  'p-6 rounded-3xl border shadow-sm',
                  evaluation.redundancy.is_redundant
                    ? 'border-amber-500/40 bg-amber-500/5'
                    : 'border-emerald-500/40 bg-emerald-500/5'
                )}
              >
                <div className="flex items-start gap-3">
                  {evaluation.redundancy.is_redundant ? (
                    <AlertTriangle
                      className="h-6 w-6 text-amber-500 shrink-0 mt-0.5"
                      aria-hidden="true"
                    />
                  ) : (
                    <CheckCircle2
                      className="h-6 w-6 text-emerald-500 shrink-0 mt-0.5"
                      aria-hidden="true"
                    />
                  )}
                  <div className="space-y-1">
                    <h3 className="font-bold text-foreground">
                      {evaluation.redundancy.is_redundant
                        ? 'Ya tienes una prenda muy parecida'
                        : 'Es una prenda nueva para tu guardarropa'}
                    </h3>
                    <p className="text-xs text-muted-foreground leading-relaxed">
                      {evaluation.redundancy.message}
                    </p>
                  </div>
                </div>
              </Card>

              {/* Dictamen y Métricas de Utilidad */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                <BentoCard className="p-6 rounded-3xl border-border/80 bg-background/85 shadow-sm space-y-2">
                  <div className="flex items-center gap-2 text-muted-foreground text-xs font-medium">
                    <Layers className="h-4 w-4 text-accent" aria-hidden="true" />
                    <span>Prendas compatibles</span>
                  </div>
                  <div className="text-3xl font-black text-foreground">
                    {evaluation.compatible_garments_count}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Prendas de tu armario que combinan bien con ella
                  </p>
                </BentoCard>

                <BentoCard className="p-6 rounded-3xl border-border/80 bg-background/85 shadow-sm space-y-2">
                  <div className="flex items-center gap-2 text-muted-foreground text-xs font-medium">
                    <Sparkles className="h-4 w-4 text-accent" aria-hidden="true" />
                    <span>Combinaciones posibles</span>
                  </div>
                  <div className="text-3xl font-black text-foreground">
                    {evaluation.potential_outfits_count}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Combinaciones de estilo listas para usar
                  </p>
                </BentoCard>
              </div>

              {/* Veredicto de compra */}
              <Card className="p-6 rounded-3xl bg-accent/5 border-accent/20 shadow-sm space-y-2">
                <div className="flex items-center gap-2">
                  <Badge
                    variant="outline"
                    className="rounded-full border-accent text-accent font-semibold text-xs"
                  >
                    Recomendación
                  </Badge>
                </div>
                <p className="text-sm font-medium text-foreground leading-relaxed">
                  {evaluation.verdict}
                </p>
              </Card>
            </div>
          </div>

          {/* Outfits Potenciales */}
          <div className="space-y-4 pt-2">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-xl font-bold tracking-tight text-foreground">
                  Nuevas combinaciones que puedes armar ({evaluation.potential_outfits.length})
                </h2>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Puedes probarte cualquiera de estas combinaciones con tu propia foto en el
                  probador virtual.
                </p>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {evaluation.potential_outfits.map(outfit => (
                <BentoCard
                  key={outfit.outfit_id}
                  className="p-6 flex flex-col justify-between rounded-3xl border border-border/80 bg-background/85 shadow-sm"
                >
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-sm capitalize text-foreground">
                        {outfit.aesthetic.replace(/_/g, ' ')}
                      </span>
                      <Badge variant="outline" className="rounded-full text-xs font-mono">
                        {outfit.garments.length} prendas
                      </Badge>
                    </div>

                    {outfit.reason && (
                      <p className="text-xs text-muted-foreground bg-muted/40 p-3 rounded-2xl border border-border/40">
                        {outfit.reason}
                      </p>
                    )}

                    <div className="space-y-1.5 pt-1">
                      <div className="flex justify-between text-xs text-muted-foreground">
                        <span>Armonía cromática</span>
                        <span className="font-semibold text-accent">
                          {Math.round(outfit.chromatic_score * 100)}%
                        </span>
                      </div>
                      <Progress
                        value={Math.round(outfit.chromatic_score * 100)}
                        className="h-1.5 rounded-full"
                      />
                    </div>
                  </div>

                  <div className="pt-4 mt-4 border-t border-border/60">
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => router.push(`/try-on?outfit=${outfit.outfit_id}`)}
                      className="w-full rounded-full gap-2 text-xs"
                    >
                      <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Probar en el probador</span>
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Button>
                  </div>
                </BentoCard>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
