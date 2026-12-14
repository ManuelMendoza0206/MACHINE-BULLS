import { useState, type JSX, type ReactNode } from 'react';
import { Card, CardContent, CardFooter } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils/cn';

export interface GarmentCardProps {
  imageUrl: string;
  category: string;
  dominantAesthetic: string;
  /** Renders the image as a toggle button when provided (capsule catalog selection). */
  selected?: boolean;
  onToggleSelect?: () => void;
  footer?: ReactNode;
  className?: string;
}

/**
 * Shared presentational card for a garment — reused by `GarmentAnalysisResult` (read view)
 * and `CapsuleCatalogGrid`. `alt` is always derived from real category/aesthetic data, per
 * `frontend-plan.md` §8 ("nunca alt=\"\" en imágenes de producto").
 */
export function GarmentCard({
  imageUrl,
  category,
  dominantAesthetic,
  selected = false,
  onToggleSelect,
  footer,
  className,
}: GarmentCardProps): JSX.Element {
  const [imageError, setImageError] = useState(false);
  const alt = `${category}, estética ${dominantAesthetic}`;

  const image = (
    <div className="relative aspect-square w-full overflow-hidden bg-garment-studio">
      {imageError ? (
        <div className="flex h-full w-full items-center justify-center p-3 text-center text-xs text-neutral-600">
          Vista previa no disponible
        </div>
      ) : (
        // eslint-disable-next-line @next/next/no-img-element -- processed_image_url acepta cualquier host configurado
        <img
          src={imageUrl}
          alt={alt}
          loading="lazy"
          decoding="async"
          onError={() => setImageError(true)}
          className="h-full w-full object-contain p-2 transition-transform duration-300 group-hover:scale-[1.03]"
        />
      )}
    </div>
  );

  return (
    <Card
      className={cn(
        'group overflow-hidden rounded-2xl border border-border/80 bg-background/80 shadow-xs transition-all duration-200 hover:border-accent/40 hover:shadow-md',
        selected && 'ring-2 ring-accent border-accent',
        className
      )}
    >
      {onToggleSelect ? (
        // 44px+ touch target: the whole image area is the control (frontend-plan.md §8).
        <button
          type="button"
          onClick={onToggleSelect}
          aria-pressed={selected}
          className="block w-full min-h-11 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {image}
        </button>
      ) : (
        image
      )}
      <CardContent className="space-y-1.5 p-3">
        <p className="truncate text-sm font-medium capitalize">{category}</p>
        <Badge variant="outline">{dominantAesthetic}</Badge>
      </CardContent>
      {footer ? <CardFooter className="gap-2 p-3 pt-0">{footer}</CardFooter> : null}
    </Card>
  );
}
