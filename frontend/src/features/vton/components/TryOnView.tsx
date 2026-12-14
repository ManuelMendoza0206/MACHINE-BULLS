'use client';

import { useEffect, useRef, useState, type JSX } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { PhotoConsentGate } from '@/features/garments/components/PhotoConsentGate';
import { GarmentDropzone } from '@/features/garments/components/GarmentDropzone';
import { listCapsuleGarments } from '@/features/garments/api/listCapsuleGarments';
import { listGarments } from '@/features/garments/api/listGarments';
import { getOutfit } from '@/features/outfits/api/getOutfit';
import { recommendOutfits } from '@/features/outfits/api/recommendOutfits';
import { useMe } from '@/features/auth/hooks/useMe';
import { createVtonJob, createVtonMultilayerJob } from '@/features/vton/api/createVtonJob';
import { getVtonJobStatus } from '@/features/vton/api/getVtonJobStatus';
import { useVtonJobStatus } from '@/features/vton/hooks/useVtonJobStatus';
import { CompareView } from '@/features/vton/components/CompareView';
import { downloadVtonJob, shareVtonJob } from '@/features/vton/api/shareVtonJob';
import { getCanonicalPhoto } from '@/features/profile/api/canonicalPhoto';
import {
  checkCachedVtonResult,
  setCachedVtonResult,
} from '@/features/vton/lib/checkCachedVtonResult';
import { mapStatusToUserMessage } from '@/lib/api/mapStatusToUserMessage';
import { ApiError } from '@/lib/errors';
import { rotateImageFile } from '@/lib/vision/transformImage';
import type { OutfitPosition } from '@/schemas/api/outfits';
import type { VtonGarmentLayer } from '@/schemas/api/vton';
import {
  CheckCircle2,
  Layers,
  Lock,
  RefreshCw,
  RotateCcw,
  RotateCw,
  ShieldAlert,
  Upload,
} from 'lucide-react';

const POSITION_LABEL: Record<OutfitPosition, string> = {
  top: 'Parte superior',
  bottom: 'Parte inferior',
  dress: 'Vestido',
  footwear: 'Calzado',
  outerwear: 'Abrigo',
  bag: 'Bolso',
};

const STAGE_LABELS: Record<string, string> = {
  queued: 'En cola',
  validating: 'Revisando postura',
  preprocessing: 'Preparando foto y prendas',
  pose_estimation: 'Ubicando puntos del cuerpo',
  generating: 'Generando tu prueba virtual',
  layering: 'Combinando prendas',
  uploading: 'Guardando resultado',
  completed: 'Listo',
  failed: 'No se pudo completar',
};

function getStageStepIndex(stage: string | null): 1 | 2 | 3 {
  if (stage === 'layering' || stage === 'uploading' || stage === 'completed') return 3;
  if (stage === 'pose_estimation' || stage === 'generating') return 2;
  return 1;
}

function normalizePositionParam(raw: string | null): OutfitPosition {
  if (
    raw === 'top' ||
    raw === 'bottom' ||
    raw === 'dress' ||
    raw === 'footwear' ||
    raw === 'outerwear' ||
    raw === 'bag'
  ) {
    return raw;
  }
  return 'top';
}

function sanitizeImageParam(raw: string | null): string | null {
  if (!raw) return null;
  if (raw.startsWith('http://') || raw.startsWith('https://') || raw.startsWith('/')) {
    return raw;
  }
  return null;
}

type CreateJobVars =
  | { mode: 'outfit'; image: File | null; outfitId: string; useCanonical: boolean }
  | { mode: 'layers'; image: File | null; layers: VtonGarmentLayer[]; useCanonical: boolean };

/** Techo de polling configurable por entorno (ms). El job NUNCA se cancela al alcanzarlo. */
function getPollTimeoutMs(): number {
  return Number(process.env['NEXT_PUBLIC_VTON_POLL_TIMEOUT_MS'] ?? 90_000);
}

function ComparisonResult({
  jobId,
  originalUrl,
  originalLabel,
  comparisonLabel,
}: {
  jobId: string;
  originalUrl: string;
  originalLabel: string;
  comparisonLabel: string;
}): JSX.Element {
  const result = useVtonJobStatus({ jobId, timeoutMs: getPollTimeoutMs() });

  if (result.status === 'completed' && result.data?.result_url) {
    return (
      <CompareView
        originalUrl={originalUrl}
        comparisonUrl={result.data.result_url}
        originalLabel={originalLabel}
        comparisonLabel={comparisonLabel}
      />
    );
  }

  if (result.status === 'failed') {
    return (
      <p role="alert">
        {result.data?.error_message || 'No se pudo generar el resultado alternativo.'}
      </p>
    );
  }

  if (result.status === 'timeout') {
    return (
      <p role="status">La comparación sigue procesándose. Podrás consultarla en el historial.</p>
    );
  }

  return <p role="status">Generando resultado alternativo…</p>;
}
/** Backoff: 1s, 1.5s, 2.25s… techo 5s. */
const POLL_BASE_MS = 1_000;
const POLL_MAX_MS = 5_000;

type Phase = 'idle' | 'processing' | 'completed' | 'failed' | 'timeout';

function describeCreateError(error: unknown): string {
  if (error instanceof ApiError) return mapStatusToUserMessage(error.status, error.responseBody);
  return 'No pudimos generar la prueba. Revisa tu conexión e intenta de nuevo.';
}

/**
 * `/try-on` composition root: outfit elegido en `/outfits` (query `?outfit=<id>`),
 * foto del usuario y ciclo de vida del job VTON (crear → poll con backoff →
 * resultado | fallo | timeout local).
 *
 * Decisiones alineadas con vton-flow/spec.md:
 * - Protección de doble submit: el botón queda deshabilitado mientras la
 *   creación del job está en vuelo (la mutación más costosa).
 * - Polling con backoff exponencial y timeout LOCAL: al agotarse el techo se
 *   muestra un estado de timeout con opción de reanudar la consulta; el job
 *   sigue vivo en el backend (no se manda ninguna cancelación).
 * - Todo mensaje mostrado es de negocio (`error_message` del backend), jamás
 *   un stack trace.
 */
export function TryOnView(): JSX.Element {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryOutfitId = searchParams.get('outfit') ?? searchParams.get('outfit_id');
  const queryGarmentId = searchParams.get('garment');
  const singleGarmentPosition = normalizePositionParam(searchParams.get('position'));
  const safeQueryImage = sanitizeImageParam(searchParams.get('image'));
  const isSingleGarmentMode = Boolean(queryGarmentId && !queryOutfitId);

  const { data: me } = useMe();
  const recommendedQuery = useQuery({
    queryKey: ['outfits', 'recommend', me?.user_id],
    queryFn: ({ signal }) => {
      if (!me) throw new Error('sin identidad del backend');
      return recommendOutfits({ user_id: me.user_id }, signal);
    },
    // Si la URL ya trae outfit o prenda única, no necesitamos llamar al recomendador otra vez.
    enabled: Boolean(me) && !isSingleGarmentMode && !queryOutfitId,
    staleTime: 60_000,
  });

  const availableOutfits = recommendedQuery.data?.outfits ?? [];
  const effectiveOutfitId = queryOutfitId ?? availableOutfits[0]?.outfit_id ?? null;
  const cacheKeyId = isSingleGarmentMode ? `garment:${queryGarmentId}` : effectiveOutfitId;

  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [isRotating, setIsRotating] = useState<boolean>(false);
  const [wantsCustomPhoto, setWantsCustomPhoto] = useState<boolean>(false);
  const [canonicalSelected, setCanonicalSelected] = useState<boolean>(false);
  const [phase, setPhase] = useState<Phase>('idle');

  const defaultPhotoUrl = me?.default_vton_photo_url ?? null;
  const usingDefaultPhoto = Boolean(defaultPhotoUrl && !file && !wantsCustomPhoto);
  const usingCanonicalPhoto = usingDefaultPhoto || canonicalSelected;
  const activePreviewUrl = previewUrl ?? (usingDefaultPhoto ? defaultPhotoUrl : null);
  const activePhotoCacheKey: File | string | null =
    file ?? (usingDefaultPhoto && defaultPhotoUrl ? `default:${defaultPhotoUrl}` : null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobStage, setJobStage] = useState<string | null>(null);
  const [resultUrl, setResultUrl] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [comparisonOpen, setComparisonOpen] = useState(false);
  const [comparisonOutfitId, setComparisonOutfitId] = useState('');
  const [comparisonJobId, setComparisonJobId] = useState<string | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);
  const [isCheckingManual, setIsCheckingManual] = useState(false);
  const [manualCheckMsg, setManualCheckMsg] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [shareMessage, setShareMessage] = useState<string | null>(null);
  const [isSharing, setIsSharing] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);
  const [downloadMessage, setDownloadMessage] = useState<string | null>(null);
  const [isVisible, setIsVisible] = useState(() =>
    typeof document !== 'undefined' ? document.visibilityState === 'visible' : true
  );
  const startedAtRef = useRef(0);
  const pausedAtRef = useRef<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const outfit = useQuery({
    queryKey: ['outfit', effectiveOutfitId],
    queryFn: ({ signal }) => getOutfit(effectiveOutfitId as string, signal),
    enabled: Boolean(effectiveOutfitId) && !isSingleGarmentMode,
  });

  const capsule = useQuery({
    queryKey: ['capsule'],
    queryFn: ({ signal }) => listCapsuleGarments(signal),
  });

  const myGarments = useQuery({
    queryKey: ['garments-list'],
    queryFn: ({ signal }) => listGarments(signal),
  });

  const canonicalPhoto = useQuery({
    queryKey: ['canonical-photo'],
    queryFn: ({ signal }) => getCanonicalPhoto(signal),
  });
  const hasCanonicalPhoto = Boolean(
    !defaultPhotoUrl && canonicalPhoto.data?.has_canonical && canonicalPhoto.data.photo_url
  );

  const comparisonOptionsQuery = useQuery({
    queryKey: ['outfits', 'comparison-options', me?.user_id],
    queryFn: ({ signal }) => {
      if (!me) throw new Error('sin identidad del backend');
      return recommendOutfits({ user_id: me.user_id }, signal);
    },
    enabled: comparisonOpen && Boolean(me) && Boolean(queryOutfitId),
    staleTime: 60_000,
  });

  const createJob = useMutation({
    mutationFn: (vars: CreateJobVars) =>
      vars.mode === 'layers'
        ? createVtonMultilayerJob(vars.image, vars.layers, { useCanonical: vars.useCanonical })
        : createVtonJob(vars.image, vars.outfitId, { useCanonical: vars.useCanonical }),
  });
  type CreateComparisonVars = { image: File | null; id: string; useCanonical: boolean };
  const createComparisonJob = useMutation({
    mutationFn: (vars: CreateComparisonVars) =>
      createVtonJob(vars.image, vars.id, { useCanonical: vars.useCanonical }),
  });

  const comparisonOptions = queryOutfitId
    ? (comparisonOptionsQuery.data?.outfits ?? [])
    : availableOutfits;
  const comparisonOutfit = comparisonOptions.find(item => item.outfit_id === comparisonOutfitId);

  // Detector de visibilidad de pestaña (visibilityState)
  useEffect(() => {
    const handleVisibility = (): void => {
      const visible = typeof document !== 'undefined' && document.visibilityState === 'visible';
      setIsVisible(visible);

      if (visible) {
        if (pausedAtRef.current !== null) {
          const pausedDuration = Date.now() - pausedAtRef.current;
          startedAtRef.current += pausedDuration;
          pausedAtRef.current = null;
        }
        if (phase === 'processing' && jobId) {
          void getVtonJobStatus(jobId)
            .then(status => {
              setJobStage(status.stage ?? null);
              if (status.status === 'completed') {
                setResultUrl(status.result_url ?? null);
                setPhase('completed');
              } else if (status.status === 'failed') {
                setFailure(status.error_message ?? 'No pudimos generar la prueba virtual.');
                setPhase('failed');
              } else {
                setAttempt(a => a + 1);
              }
            })
            .catch(() => setAttempt(a => a + 1));
        }
      } else {
        pausedAtRef.current = Date.now();
        if (timerRef.current) {
          clearTimeout(timerRef.current);
          timerRef.current = null;
        }
      }
    };

    document.addEventListener('visibilitychange', handleVisibility);
    return () => document.removeEventListener('visibilitychange', handleVisibility);
  }, [phase, jobId]);

  // Contador de tiempo de inferencia (solo corre mientras la pestaña está visible)
  useEffect(() => {
    if (phase !== 'processing' || !isVisible) return;
    const interval = setInterval(() => {
      setElapsedSec(s => s + 1);
    }, 1000);
    return () => clearInterval(interval);
  }, [phase, isVisible]);

  // Loop de polling: cada re-ejecución de `attempt` agenda la próxima consulta
  // con backoff; se pausa si la pestaña está oculta (document.visibilityState !== 'visible').
  useEffect(() => {
    if (phase !== 'processing' || !jobId || !isVisible) return;

    if (Date.now() - startedAtRef.current > getPollTimeoutMs()) {
      setPhase('timeout');
      return;
    }

    const delay = Math.min(POLL_BASE_MS * 1.5 ** attempt, POLL_MAX_MS);
    timerRef.current = setTimeout(() => {
      if (typeof document !== 'undefined' && document.visibilityState !== 'visible') {
        return;
      }
      void getVtonJobStatus(jobId)
        .then(status => {
          setJobStage(status.stage ?? null);
          if (status.status === 'completed') {
            const completedUrl = status.result_url ?? null;
            setResultUrl(completedUrl);
            setPhase('completed');
            if (completedUrl && activePhotoCacheKey && cacheKeyId) {
              setCachedVtonResult(cacheKeyId, activePhotoCacheKey, completedUrl, jobId);
            }
          } else if (status.status === 'failed') {
            const msg =
              status.error_message && status.error_message.trim().length > 0
                ? status.error_message
                : 'No pudimos generar la prueba virtual. Intenta con otra foto o prenda.';
            setFailure(msg);
            setPhase('failed');
          } else {
            setAttempt(a => a + 1);
          }
        })
        .catch(() => setAttempt(a => a + 1)); // error transitorio: el backoff reintenta
    }, delay);

    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [phase, jobId, attempt, isVisible, cacheKeyId, activePhotoCacheKey]);

  const resetJobState = (): void => {
    setResultUrl(null);
    setFailure(null);
    setCreateError(null);
    setJobId(null);
    setJobStage(null);
    setAttempt(0);
    setElapsedSec(0);
    pausedAtRef.current = null;
    setManualCheckMsg(null);
    setDownloadMessage(null);
    setPhase('idle');
    setComparisonOpen(false);
    setComparisonOutfitId('');
    setComparisonJobId(null);
    createComparisonJob.reset();
  };

  const resetPhoto = (): void => {
    if (previewUrl && previewUrl.startsWith('blob:')) URL.revokeObjectURL(previewUrl);
    setFile(null);
    setCanonicalSelected(false);
    setPreviewUrl(null);
    setWantsCustomPhoto(true);
    resetJobState();
  };

  const resetToDefaultPhoto = (): void => {
    if (previewUrl && previewUrl.startsWith('blob:')) URL.revokeObjectURL(previewUrl);
    setFile(null);
    setCanonicalSelected(false);
    setPreviewUrl(null);
    setWantsCustomPhoto(false);
    resetJobState();
  };

  const loadSample = async (url: string, filename: string): Promise<void> => {
    try {
      const res = await fetch(url);
      const blob = await res.blob();
      const sampleFile = new File([blob], filename, { type: 'image/jpeg' });
      handleFiles([sampleFile]);
    } catch {
      // Entornos de prueba o sin fetch disponible
    }
  };

  const handleFiles = (files: File[]): void => {
    const first = files[0];
    if (!first) return;
    if (previewUrl && previewUrl.startsWith('blob:')) URL.revokeObjectURL(previewUrl);
    setCanonicalSelected(false);
    setFile(first);
    setPreviewUrl(URL.createObjectURL(first));
    setWantsCustomPhoto(true);
    setCreateError(null);
  };

  const handleRotatePhoto = async (deltaDegrees: number): Promise<void> => {
    if (!file || isRotating || phase === 'processing') return;
    setIsRotating(true);
    setCreateError(null);
    try {
      const rotated = await rotateImageFile(file, deltaDegrees);
      if (previewUrl && previewUrl.startsWith('blob:')) URL.revokeObjectURL(previewUrl);
      setFile(rotated);
      setPreviewUrl(URL.createObjectURL(rotated));
    } catch {
      setCreateError('No pudimos rotar la imagen. Intenta de nuevo.');
    } finally {
      setIsRotating(false);
    }
  };

  const selectCanonicalPhoto = (): void => {
    const photoUrl = canonicalPhoto.data?.photo_url;
    if (!photoUrl) return;
    if (previewUrl && previewUrl.startsWith('blob:')) URL.revokeObjectURL(previewUrl);
    setFile(null);
    setCanonicalSelected(true);
    setWantsCustomPhoto(false);
    setPreviewUrl(photoUrl);
    setCreateError(null);
  };

  const submit = (): void => {
    // Doble-submit: no re-entra mientras la creación del job esté en vuelo
    // ni mientras haya un job corriendo.
    if (
      (!activePhotoCacheKey && !canonicalSelected) ||
      !cacheKeyId ||
      createJob.isPending ||
      phase === 'processing'
    ) {
      return;
    }

    // Reuso de cache: si ya existe un resultado en la sesión para el par (outfit|prenda, foto),
    // se muestra directo sin disparar un nuevo POST /vton/try-on ni gastar GPU.
    // La foto canónica explícita de `/me/canonical-photo` no se cachea si cambió en perfil.
    if (activePhotoCacheKey) {
      const cached = checkCachedVtonResult(cacheKeyId, activePhotoCacheKey);
      if (cached) {
        setJobId(cached.jobId);
        setResultUrl(cached.resultUrl);
        setFailure(null);
        setCreateError(null);
        setPhase('completed');
        return;
      }
    }

    setCreateError(null);
    setElapsedSec(0);
    const imageToSend = usingCanonicalPhoto ? null : file;
    const payload: CreateJobVars =
      isSingleGarmentMode && queryGarmentId
        ? {
            mode: 'layers',
            image: imageToSend,
            layers: [{ garment_id: queryGarmentId, position: singleGarmentPosition }],
            useCanonical: usingCanonicalPhoto,
          }
        : {
            mode: 'outfit',
            image: imageToSend,
            outfitId: effectiveOutfitId as string,
            useCanonical: usingCanonicalPhoto,
          };

    createJob.mutate(payload, {
      onSuccess: job => {
        setJobId(job.job_id);
        setJobStage('queued');
        startedAtRef.current = Date.now();
        setAttempt(0);
        setPhase('processing');
      },
      onError: error => setCreateError(describeCreateError(error)),
    });
  };

  const resumePolling = (): void => {
    startedAtRef.current = Date.now();
    pausedAtRef.current = null;
    setAttempt(0);
    setElapsedSec(0);
    setManualCheckMsg(null);
    setPhase('processing');
  };

  const handleShare = async (): Promise<void> => {
    if (!jobId) return;
    setIsSharing(true);
    setShareMessage(null);
    try {
      const res = await shareVtonJob(jobId);
      if (typeof navigator !== 'undefined' && navigator.clipboard) {
        await navigator.clipboard.writeText(res.share_url);
        setShareMessage('¡Enlace copiado al portapapeles! Expira en 24 horas.');
      } else {
        setShareMessage(`Enlace para compartir: ${res.share_url}`);
      }
    } catch {
      setShareMessage('No pudimos generar el enlace para compartir.');
    } finally {
      setIsSharing(false);
    }
  };

  const handleDownload = async (): Promise<void> => {
    if (!jobId) return;
    setIsDownloading(true);
    setDownloadMessage(null);
    try {
      const blob = await downloadVtonJob(jobId);
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = objectUrl;
      link.download = `styleme-look-${jobId.slice(0, 8)}.jpg`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      // Dar tiempo al navegador a iniciar la descarga antes de liberar el blob.
      setTimeout(() => URL.revokeObjectURL(objectUrl), 1_000);
    } catch {
      setDownloadMessage('No pudimos descargar la imagen. Intenta de nuevo.');
    } finally {
      setIsDownloading(false);
    }
  };

  const handleManualCheck = async (): Promise<void> => {
    if (!jobId) return;
    setIsCheckingManual(true);
    setManualCheckMsg(null);
    try {
      const status = await getVtonJobStatus(jobId);
      setJobStage(status.stage ?? null);
      if (status.status === 'completed') {
        setResultUrl(status.result_url ?? null);
        setPhase('completed');
      } else if (status.status === 'failed') {
        const msg =
          status.error_message && status.error_message.trim().length > 0
            ? status.error_message
            : 'No pudimos generar la prueba virtual. Intenta con otra foto o prenda.';
        setFailure(msg);
        setPhase('failed');
      } else {
        setManualCheckMsg(
          'El servidor aún está procesando la prueba virtual. Puedes esperar o consultar tu historial más tarde.'
        );
      }
    } catch {
      setManualCheckMsg('No pudimos conectar con el servidor para comprobar el estado.');
    } finally {
      setIsCheckingManual(false);
    }
  };

  if (!isSingleGarmentMode && !effectiveOutfitId) {
    return (
      <div className="rounded-lg border border-border p-6 text-center">
        <p className="font-semibold">Elige un outfit primero</p>
        <p className="mt-2 text-sm text-muted-foreground">
          El probador trabaja sobre una combinación armada en la sección de outfits.
        </p>
        <Button type="button" className="mt-4" onClick={() => router.push('/outfits')}>
          Ver outfits
        </Button>
      </div>
    );
  }

  if (!isSingleGarmentMode && outfit.isLoading) {
    return <Skeleton className="h-48 w-full rounded-lg" />;
  }

  if (!isSingleGarmentMode && (outfit.isError || !outfit.data)) {
    return (
      <div className="rounded-lg border border-border p-6 text-center">
        <p className="font-semibold">No encontramos ese outfit</p>
        <p className="mt-2 text-sm text-muted-foreground">
          Puede que la recomendación ya no esté disponible.
        </p>
        <Button type="button" className="mt-4" onClick={() => router.push('/outfits')}>
          Ver outfits
        </Button>
      </div>
    );
  }

  const images = new Map<string, string>();
  for (const g of capsule.data?.garments ?? []) {
    images.set(g.id, g.processed_image_url);
  }
  for (const g of myGarments.data?.garments ?? []) {
    images.set(g.id, g.processed_image_url);
  }

  const singleGarmentSrc = queryGarmentId
    ? (images.get(queryGarmentId) ?? safeQueryImage)
    : safeQueryImage;
  const activeStepIndex = getStageStepIndex(jobStage);
  const stageDisplay = jobStage ? (STAGE_LABELS[jobStage] ?? jobStage) : null;
  const failureMessage =
    failure || 'No pudimos generar la prueba virtual. Intenta con otra foto o prenda.';

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
      {/* Columna Izquierda: Outfit elegido o prenda candidata individual */}
      <Card className="lg:col-span-5 flex flex-col justify-between rounded-3xl border border-border/80 bg-background/85 shadow-sm p-6 sm:p-7">
        <div className="space-y-6">
          <div className="flex items-center justify-between pb-3 border-b border-border/60">
            <div>
              <h2 className="text-xl font-bold tracking-tight text-foreground">
                {isSingleGarmentMode ? 'Prenda a probar' : 'Outfit a probar'}
              </h2>
              {!isSingleGarmentMode && availableOutfits.length > 1 && (
                <p className="text-xs text-muted-foreground mt-0.5">
                  {availableOutfits.length} combinaciones disponibles
                </p>
              )}
              {isSingleGarmentMode && (
                <p className="text-xs text-muted-foreground mt-0.5">
                  Prueba individual desde Asistente de compra
                </p>
              )}
            </div>
            <div className="flex items-center gap-2">
              <Badge
                variant="outline"
                className="border-accent/40 text-accent font-mono text-xs capitalize px-2.5 py-0.5"
              >
                {isSingleGarmentMode
                  ? POSITION_LABEL[singleGarmentPosition]
                  : outfit.data!.aesthetic.replace(/_/g, ' ')}
              </Badge>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7 px-2.5 text-xs text-muted-foreground hover:text-foreground rounded-full"
                onClick={() => router.push(isSingleGarmentMode ? '/shopping' : '/outfits')}
              >
                {isSingleGarmentMode ? 'Volver a compras' : 'Cambiar'}
              </Button>
            </div>
          </div>

          {isSingleGarmentMode ? (
            <div className="space-y-2">
              <p className="text-xs font-semibold text-foreground">Prenda seleccionada:</p>
              <div className="mx-auto max-w-52 aspect-square overflow-hidden rounded-2xl bg-muted/50 border border-border/60">
                {singleGarmentSrc ? (
                  // eslint-disable-next-line @next/next/no-img-element -- URL arbitraria del backend
                  <img
                    src={singleGarmentSrc}
                    alt={`Prenda candidata (${POSITION_LABEL[singleGarmentPosition]})`}
                    className="h-full w-full object-contain p-2"
                  />
                ) : (
                  <span className="flex h-full items-center justify-center p-4 text-center text-xs text-muted-foreground">
                    {POSITION_LABEL[singleGarmentPosition]}
                  </span>
                )}
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              <p className="text-xs font-semibold text-foreground">Prendas combinadas:</p>
              <ul className="grid grid-cols-4 gap-2.5" aria-label="Prendas del outfit">
                {outfit.data!.garments.map(ref => {
                  const src = images.get(ref.garment_id);
                  return (
                    <li
                      key={ref.garment_id}
                      className="group relative aspect-square overflow-hidden rounded-2xl bg-garment-studio border border-border/60 transition-all hover:border-accent/50 hover:shadow-xs"
                    >
                      {src ? (
                        // eslint-disable-next-line @next/next/no-img-element -- URL arbitraria del backend
                        <img
                          src={src}
                          alt={POSITION_LABEL[ref.position]}
                          className="h-full w-full object-contain p-1.5 transition-transform duration-300 group-hover:scale-105"
                        />
                      ) : (
                        <span className="flex h-full items-center justify-center p-1 text-center text-[11px] text-muted-foreground">
                          {POSITION_LABEL[ref.position]}
                        </span>
                      )}
                      <span className="absolute bottom-1 left-1 right-1 rounded-md bg-background/85 px-1 py-0.5 text-[9px] font-mono font-medium text-foreground text-center truncate backdrop-blur-xs">
                        {POSITION_LABEL[ref.position].split(' ')[1] ?? POSITION_LABEL[ref.position]}
                      </span>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          {/* Secuencia anatómica por capas */}
          <div className="space-y-2.5 rounded-2xl border border-border/60 bg-muted/30 p-4">
            <p className="text-xs font-semibold text-foreground">Orden de prueba por prenda:</p>
            <div className="space-y-2 text-xs text-muted-foreground">
              <div className="flex items-center justify-between text-[11px]">
                <span className="flex items-center gap-1.5">
                  <span className="flex h-4 w-4 items-center justify-center rounded-full bg-accent/15 text-[10px] font-mono font-bold text-accent">
                    1
                  </span>
                  Parte inferior
                </span>
                <span className="font-mono text-[10px] text-foreground">
                  Pantalón, falda o short
                </span>
              </div>
              <div className="flex items-center justify-between text-[11px]">
                <span className="flex items-center gap-1.5">
                  <span className="flex h-4 w-4 items-center justify-center rounded-full bg-accent/15 text-[10px] font-mono font-bold text-accent">
                    2
                  </span>
                  Parte superior
                </span>
                <span className="font-mono text-[10px] text-foreground">
                  Camiseta, camisa o top
                </span>
              </div>
              <div className="flex items-center justify-between text-[11px]">
                <span className="flex items-center gap-1.5">
                  <span className="flex h-4 w-4 items-center justify-center rounded-full bg-accent/15 text-[10px] font-mono font-bold text-accent">
                    3
                  </span>
                  Abrigo
                </span>
                <span className="font-mono text-[10px] text-foreground">
                  Chaqueta o capa exterior
                </span>
              </div>
            </div>
          </div>
        </div>

        <div className="pt-4 mt-4 border-t border-border/50 text-[11px] text-muted-foreground flex items-center justify-between">
          <span>Colocamos cada prenda en orden</span>
          <span className="font-mono text-accent">De abajo hacia arriba</span>
        </div>
      </Card>

      {/* Columna Derecha: Foto del usuario + Pipeline + Inferencia (Bento Modular) */}
      <Card className="lg:col-span-7 flex flex-col justify-between rounded-3xl border border-border/80 bg-background/85 shadow-sm p-6 sm:p-7">
        <div className="space-y-6">
          <div className="flex items-center justify-between pb-3 border-b border-border/60">
            <div>
              <h2 className="text-xl font-bold tracking-tight text-foreground">Tu foto</h2>
              <p className="text-xs text-muted-foreground mt-0.5">De frente y de cuerpo entero</p>
            </div>
            <span className="text-xs font-mono text-muted-foreground bg-muted/60 px-2.5 py-1 rounded-full">
              Revisión de postura
            </span>
          </div>
          <PhotoConsentGate variant="vton">
            <div className="space-y-4">
              {activePreviewUrl ? (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    {usingDefaultPhoto ? (
                      <Badge
                        variant="success"
                        className="rounded-full text-[11px] font-medium gap-1.5"
                      >
                        <Lock className="h-3 w-3" aria-hidden="true" />
                        Foto guardada de tu perfil (por defecto)
                      </Badge>
                    ) : (
                      <Badge variant="outline" className="rounded-full text-[11px] font-medium">
                        {defaultPhotoUrl
                          ? 'Foto temporal · solo para esta prueba'
                          : 'Foto seleccionada para esta prueba'}
                      </Badge>
                    )}
                    {!usingDefaultPhoto && defaultPhotoUrl && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="h-7 px-2.5 text-xs"
                        onClick={resetToDefaultPhoto}
                      >
                        Usar mi foto guardada
                      </Button>
                    )}
                  </div>
                  <div className="relative aspect-[3/4] w-full overflow-hidden rounded-lg bg-muted">
                    {/* eslint-disable-next-line @next/next/no-img-element -- object URL local o foto privada del usuario */}
                    <img
                      src={activePreviewUrl}
                      alt="Foto seleccionada para la prueba virtual"
                      className="h-full w-full object-contain"
                    />
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    {usingDefaultPhoto ? (
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={() => setWantsCustomPhoto(true)}
                        className="gap-1.5"
                      >
                        <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                        Usar otra foto (solo esta vez)
                      </Button>
                    ) : (
                      <div className="flex flex-wrap items-center gap-1.5">
                        {file && (
                          <>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              disabled={isRotating || phase === 'processing'}
                              onClick={() => void handleRotatePhoto(-90)}
                              aria-label="Rotar foto 90 grados a la izquierda"
                              className="gap-1 px-2.5 text-xs"
                            >
                              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>-90°</span>
                            </Button>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              disabled={isRotating || phase === 'processing'}
                              onClick={() => void handleRotatePhoto(90)}
                              aria-label="Rotar foto 90 grados a la derecha"
                              className="gap-1 px-2.5 text-xs"
                            >
                              <RotateCw className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>+90°</span>
                            </Button>
                          </>
                        )}
                        <Button type="button" variant="secondary" size="sm" onClick={resetPhoto}>
                          Cambiar foto
                        </Button>
                      </div>
                    )}
                    <Link
                      href="/profile"
                      className="text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground"
                    >
                      Administrar foto base en Perfil
                    </Link>
                  </div>
                </div>
              ) : (
                <div className="space-y-3">
                  {defaultPhotoUrl && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-border/80 bg-muted/40 px-3.5 py-2.5 text-xs">
                      <span className="text-muted-foreground">
                        Esta subida es de <strong>un solo uso</strong> y no reemplaza tu foto base.
                      </span>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        className="h-7 text-xs"
                        onClick={resetToDefaultPhoto}
                      >
                        Volver a mi foto por defecto
                      </Button>
                    </div>
                  )}
                  {hasCanonicalPhoto && (
                    <div className="flex items-center gap-3 rounded-xl border border-accent/30 bg-accent/5 p-2.5">
                      {/* eslint-disable-next-line @next/next/no-img-element -- foto canónica del backend */}
                      <img
                        src={canonicalPhoto.data?.photo_url ?? ''}
                        alt="Tu foto guardada"
                        className="h-16 w-12 rounded-lg object-cover"
                      />
                      <div className="min-w-0 flex-1">
                        <p className="text-xs font-semibold text-foreground">
                          Usar mi foto guardada
                        </p>
                        <p className="text-[11px] text-muted-foreground">
                          Ya la guardaste antes. No hace falta subirla de nuevo.
                        </p>
                      </div>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        className="h-8 text-xs shrink-0"
                        onClick={selectCanonicalPhoto}
                      >
                        Usar
                      </Button>
                    </div>
                  )}
                  <GarmentDropzone
                    onFilesSelected={handleFiles}
                    multiple={false}
                    title="Sube tu foto de cuerpo completo"
                    subtitle="De frente, con buena luz y los brazos un poco separados"
                    badgeText="JPG, PNG, WEBP · 1 foto tuya"
                    inputAriaLabel="Seleccionar fotos tuyas para la prueba virtual"
                  />
                  {!defaultPhotoUrl && !hasCanonicalPhoto && (
                    <p className="text-[11px] text-muted-foreground text-center">
                      ¿Pruebas outfits seguido?{' '}
                      <Link
                        href="/profile"
                        className="font-medium text-foreground underline underline-offset-4 hover:text-accent"
                      >
                        Guarda tu foto base privada en Perfil
                      </Link>{' '}
                      para no tener que subirla cada vez.
                    </p>
                  )}
                  <div className="rounded-lg border border-border/80 bg-muted/30 p-3 space-y-2">
                    <p className="text-xs font-medium text-muted-foreground">
                      O prueba rápido con un ejemplo:
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        className="text-xs h-8"
                        onClick={() =>
                          void loadSample('/samples/usuario_canonico.jpg', 'usuario_canonico.jpg')
                        }
                      >
                        Modelo de ejemplo (recomendado)
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        className="text-xs h-8 text-amber-600 dark:text-amber-400"
                        onClick={() =>
                          void loadSample('/samples/usuario_apose.jpg', 'usuario_apose.jpg')
                        }
                      >
                        Ejemplo con mala postura
                      </Button>
                    </div>
                  </div>
                </div>
              )}

              <Button
                type="button"
                className="w-full"
                onClick={submit}
                disabled={
                  (!activePhotoCacheKey && !canonicalSelected) ||
                  createJob.isPending ||
                  phase === 'processing'
                }
              >
                {createJob.isPending
                  ? 'Generando…'
                  : phase === 'processing'
                    ? 'Procesando en el probador…'
                    : 'Generar prueba virtual'}
              </Button>
              {createError && (
                <div className="space-y-2.5">
                  {createError.toLowerCase().includes('pose') ||
                  createError.toLowerCase().includes('codo') ? (
                    <div className="space-y-2 rounded-xl border border-destructive/40 bg-destructive/10 p-3.5 text-left">
                      <div className="flex items-center gap-2 text-xs font-semibold text-destructive">
                        <ShieldAlert className="h-4 w-4 shrink-0" />
                        <span>Revisa tu postura en la foto</span>
                      </div>
                      <p className="text-xs text-destructive/90">{createError}</p>
                      <p className="text-[11px] text-muted-foreground leading-relaxed">
                        Para que la ropa se ajuste correctamente, tómate la foto de frente, de
                        cuerpo entero y con los brazos ligeramente separados.
                      </p>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        className="w-full text-xs font-medium h-8"
                        onClick={() =>
                          void loadSample('/samples/usuario_canonico.jpg', 'usuario_canonico.jpg')
                        }
                      >
                        Probar con modelo de ejemplo
                      </Button>
                    </div>
                  ) : null}
                  <p role="alert" className="text-sm text-destructive">
                    {createError}
                  </p>
                </div>
              )}
            </div>
          </PhotoConsentGate>

          {phase === 'processing' && (
            <div className="space-y-3.5 rounded-2xl border border-accent/30 bg-accent/5 p-4 text-center">
              <div className="flex items-center justify-between text-xs font-mono text-muted-foreground">
                <span className="flex items-center gap-1.5 font-semibold text-accent">
                  <RefreshCw className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" />{' '}
                  Generando tu prueba
                </span>
                <span>{elapsedSec}s transcurridos</span>
              </div>

              {stageDisplay && (
                <div className="flex justify-center">
                  <Badge variant="outline" className="border-accent/40 text-accent text-[11px]">
                    Etapa actual: {stageDisplay}
                  </Badge>
                </div>
              )}

              {/* Pipeline Tracker dinámico según stage */}
              <div className="space-y-2 text-left text-xs">
                <div className="flex items-center gap-2 rounded-xl border border-border/60 bg-background/90 p-2.5 shadow-2xs">
                  {activeStepIndex > 1 ? (
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                  ) : (
                    <RefreshCw className="h-4 w-4 shrink-0 animate-spin motion-reduce:animate-none text-accent" />
                  )}
                  <div className="flex-1">
                    <p className="font-medium text-foreground">1. Revisión de foto y prendas</p>
                    <p className="text-[11px] text-muted-foreground">
                      {activeStepIndex > 1 ? 'Postura lista' : (stageDisplay ?? 'Preparando foto')}
                    </p>
                  </div>
                </div>

                <div
                  className={`flex items-center gap-2 rounded-xl border p-2.5 ${
                    activeStepIndex >= 2
                      ? 'border-border/60 bg-background/90 shadow-2xs'
                      : 'border-border/40 bg-muted/40 opacity-70'
                  }`}
                >
                  {activeStepIndex > 2 ? (
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                  ) : activeStepIndex === 2 ? (
                    <RefreshCw className="h-4 w-4 shrink-0 animate-spin motion-reduce:animate-none text-accent" />
                  ) : (
                    <Layers className="h-4 w-4 shrink-0 text-muted-foreground" />
                  )}
                  <div className="flex-1">
                    <p
                      className={`font-medium ${
                        activeStepIndex >= 2 ? 'text-foreground' : 'text-muted-foreground'
                      }`}
                    >
                      2. Ajuste a tu cuerpo
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      {activeStepIndex === 2 && stageDisplay
                        ? stageDisplay
                        : 'Ubicando prendas sobre tu foto'}
                    </p>
                  </div>
                </div>

                <div
                  className={`flex items-center gap-2 rounded-xl border p-2.5 ${
                    activeStepIndex === 3
                      ? 'border-border/60 bg-background/90 shadow-2xs'
                      : 'border-border/40 bg-muted/40 opacity-70'
                  }`}
                >
                  {activeStepIndex === 3 ? (
                    <RefreshCw className="h-4 w-4 shrink-0 animate-spin motion-reduce:animate-none text-accent" />
                  ) : (
                    <Layers className="h-4 w-4 shrink-0 text-muted-foreground" />
                  )}
                  <div className="flex-1">
                    <p
                      className={`font-medium ${
                        activeStepIndex === 3 ? 'text-foreground' : 'text-muted-foreground'
                      }`}
                    >
                      3. Armado del look final
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      {activeStepIndex === 3 && stageDisplay
                        ? stageDisplay
                        : 'Mezclando las capas de ropa'}
                    </p>
                  </div>
                </div>
              </div>

              <Skeleton className="mx-auto h-2 w-full rounded-full" />
              <p className="text-sm text-muted-foreground" role="status">
                Generando la prueba virtual… ({Math.round(getPollTimeoutMs() / 1000)}s máx.)
              </p>
              <div className="pt-2 border-t border-border/40">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="w-full text-xs font-medium"
                  onClick={() => router.push('/wardrobe')}
                >
                  Seguir usando la app
                </Button>
                <p className="mt-1.5 text-[11px] text-muted-foreground">
                  La prueba virtual continuará procesándose en el servidor. Podrás revisar el
                  resultado en tu{' '}
                  <button
                    type="button"
                    onClick={() => router.push('/try-on/history')}
                    className="underline hover:text-foreground inline-flex items-center"
                  >
                    historial
                  </button>
                  .
                </p>
              </div>
            </div>
          )}

          {phase === 'timeout' && (
            <div className="space-y-3 rounded-2xl border border-amber-500/30 bg-amber-500/5 p-5 text-center">
              <p className="font-semibold text-amber-900 dark:text-amber-200">
                Está tardando más de lo normal
              </p>
              <p className="text-sm text-muted-foreground">
                Seguimos procesando tu prueba en el servidor, no se canceló.
              </p>
              {manualCheckMsg && (
                <p className="rounded-xl border border-border bg-background p-2.5 text-xs font-medium text-foreground">
                  {manualCheckMsg}
                </p>
              )}
              <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleManualCheck}
                  disabled={isCheckingManual}
                >
                  {isCheckingManual ? 'Comprobando…' : 'Verificar de nuevo'}
                </Button>
                <Button type="button" variant="secondary" size="sm" onClick={resumePolling}>
                  Reanudar espera automática
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => router.push('/try-on/history')}
                >
                  Ver en historial
                </Button>
              </div>
            </div>
          )}

          {phase === 'completed' && resultUrl && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {activePreviewUrl && (
                  <div className="space-y-1.5">
                    <p className="text-xs font-medium text-muted-foreground">Foto original</p>
                    {/* eslint-disable-next-line @next/next/no-img-element -- blob preview URL o foto privada del usuario */}
                    <img
                      src={activePreviewUrl}
                      alt="Foto original del usuario para prueba virtual"
                      className="aspect-3/4 w-full rounded-xl border border-border object-cover"
                    />
                  </div>
                )}
                <div className="space-y-1.5">
                  <p className="text-xs font-medium text-muted-foreground">Resultado con outfit</p>
                  {/* eslint-disable-next-line @next/next/no-img-element -- URL arbitraria del backend */}
                  <img
                    src={resultUrl}
                    alt={
                      outfit.data?.aesthetic
                        ? `Resultado de la prueba virtual con el outfit estética ${outfit.data.aesthetic.replace(/_/g, ' ')}`
                        : 'Resultado de la prueba virtual con el outfit aplicado'
                    }
                    className="aspect-3/4 w-full rounded-xl border border-border object-cover"
                  />
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2 pt-2">
                <Button
                  type="button"
                  size="sm"
                  onClick={() => void handleDownload()}
                  disabled={isDownloading}
                >
                  {isDownloading ? 'Descargando…' : 'Guardar imagen'}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleShare}
                  disabled={isSharing}
                >
                  {isSharing ? 'Generando...' : 'Compartir look'}
                </Button>
                <Button type="button" variant="secondary" size="sm" onClick={resetPhoto}>
                  Probar con otra foto
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => router.push('/outfits')}
                >
                  Probar otro outfit
                </Button>
                {shareMessage && (
                  <p role="status" className="w-full text-xs text-muted-foreground pt-1">
                    {shareMessage}
                  </p>
                )}
                {downloadMessage && (
                  <p role="alert" className="w-full text-xs text-destructive pt-1">
                    {downloadMessage}
                  </p>
                )}
              </div>
              <section
                className="space-y-3 border-t border-border/50 pt-4"
                aria-label="Comparar outfits"
              >
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setComparisonOpen(open => !open)}
                >
                  {comparisonOpen ? 'Cerrar comparación' : 'Comparar con otro outfit'}
                </Button>

                {comparisonOpen && (
                  <div className="space-y-3 rounded-xl border border-border/70 bg-muted/20 p-4">
                    <div>
                      <h3 className="font-semibold">Prueba otra combinación con la misma foto</h3>
                      <p className="text-xs text-muted-foreground">
                        La foto permanece en esta sesión y se vuelve a enviar para generar el otro
                        resultado.
                      </p>
                    </div>

                    {comparisonOptionsQuery.isError && queryOutfitId ? (
                      <p role="alert" className="text-sm text-destructive">
                        No pudimos cargar otras combinaciones. Intenta de nuevo más tarde.
                      </p>
                    ) : (
                      <select
                        aria-label="Outfit alternativo"
                        value={comparisonOutfitId}
                        onChange={event => setComparisonOutfitId(event.currentTarget.value)}
                        disabled={comparisonOptionsQuery.isPending && Boolean(queryOutfitId)}
                        className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
                      >
                        <option value="">
                          {comparisonOptionsQuery.isPending && queryOutfitId
                            ? 'Buscando combinaciones…'
                            : 'Elige otro outfit'}
                        </option>
                        {comparisonOptions
                          .filter(candidate => candidate.outfit_id !== effectiveOutfitId)
                          .map(candidate => (
                            <option key={candidate.outfit_id} value={candidate.outfit_id}>
                              {candidate.aesthetic.replace(/_/g, ' ')}
                            </option>
                          ))}
                      </select>
                    )}

                    {comparisonOptions.length > 0 &&
                      comparisonOptions.every(
                        candidate => candidate.outfit_id === effectiveOutfitId
                      ) && (
                        <p role="status" className="text-sm text-muted-foreground">
                          No encontramos otro outfit para comparar todavía.
                        </p>
                      )}

                    <Button
                      type="button"
                      size="sm"
                      onClick={() => {
                        if ((!file && !usingCanonicalPhoto) || !comparisonOutfitId) return;
                        createComparisonJob.mutate(
                          {
                            image: usingCanonicalPhoto ? null : file,
                            id: comparisonOutfitId,
                            useCanonical: usingCanonicalPhoto,
                          },
                          { onSuccess: job => setComparisonJobId(job.job_id) }
                        );
                      }}
                      disabled={
                        (!file && !usingCanonicalPhoto) ||
                        !comparisonOutfitId ||
                        createComparisonJob.isPending
                      }
                    >
                      {createComparisonJob.isPending
                        ? 'Creando comparación…'
                        : 'Generar comparación'}
                    </Button>

                    {createComparisonJob.isError && (
                      <p role="alert" className="text-sm text-destructive">
                        {describeCreateError(createComparisonJob.error)}
                      </p>
                    )}

                    {comparisonJobId && resultUrl && comparisonOutfit && (
                      <ComparisonResult
                        key={comparisonJobId}
                        jobId={comparisonJobId}
                        originalUrl={resultUrl}
                        originalLabel={`Outfit ${(outfit.data?.aesthetic ?? 'principal').replace(/_/g, ' ')}`}
                        comparisonLabel={`Outfit ${comparisonOutfit.aesthetic.replace(/_/g, ' ')}`}
                      />
                    )}
                  </div>
                )}
              </section>
            </div>
          )}

          {phase === 'failed' && (
            <div className="space-y-3 rounded-2xl border border-destructive/40 bg-destructive/5 p-5">
              <p className="text-xs font-semibold uppercase tracking-wider text-destructive">
                No pudimos completar la prueba virtual
              </p>
              <p
                role="alert"
                aria-label={failureMessage}
                className="text-sm font-medium text-foreground"
              >
                {failureMessage}
              </p>
              <div className="flex flex-wrap gap-2 pt-1">
                <Button type="button" size="sm" onClick={submit}>
                  Reintentar
                </Button>
                <Button type="button" variant="secondary" size="sm" onClick={resetPhoto}>
                  Probar con otra foto
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => router.push('/outfits')}
                >
                  Cambiar outfit
                </Button>
              </div>
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
