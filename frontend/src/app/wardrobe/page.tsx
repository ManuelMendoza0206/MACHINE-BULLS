import type { JSX } from 'react';
import Link from 'next/link';
import { WardrobeView } from '@/features/garments/components/WardrobeView';
import { WardrobeAnalyticsCard } from '@/features/shopping/components/WardrobeAnalyticsCard';
import { Badge } from '@/components/ui/badge';
import { BentoCard } from '@/components/ui/card';
import { Sparkles, Layers, ShieldCheck, Shirt } from 'lucide-react';

export default function WardrobePage(): JSX.Element {
  return (
    <div className="min-h-full h-full pb-20 pt-4 px-4 sm:px-6 lg:px-8 max-w-[1440px] mx-auto space-y-6 sm:space-y-8">
      {/* Bento Header: Alineación horizontal y vertical completa */}
      <section
        aria-label="Cabecera del Armario"
        className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch"
      >
        <BentoCard className="lg:col-span-7 p-6 sm:p-8 rounded-3xl justify-between border-border/80 bg-background/85 shadow-sm">
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <Badge
                variant="outline"
                className="rounded-full border-border/80 bg-muted/50 px-3 py-0.5 text-xs font-medium text-foreground"
              >
                Tu guardarropa
              </Badge>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-accent/10 px-2.5 py-0.5 text-[11px] font-medium text-accent border border-accent/20">
                <Sparkles className="h-3 w-3" />
                Detección de colores
              </span>
            </div>
            <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight text-foreground">
              Tu armario
            </h1>
            <p className="text-sm sm:text-base text-muted-foreground leading-relaxed max-w-2xl text-pretty">
              Sube fotos de tu ropa o elige básicos del catálogo para armar conjuntos y ver cómo te
              quedan.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 my-5">
            <div className="rounded-2xl border border-border/60 bg-muted/30 p-3.5 space-y-1">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <Layers className="h-3.5 w-3.5 text-accent" />
                <span>Recorte automático</span>
              </div>
              <p className="text-[11px] text-muted-foreground leading-snug">
                Quitamos el fondo y detectamos color y estilo.
              </p>
            </div>
            <Link
              href="/outfits"
              className="rounded-2xl border border-border/60 bg-muted/30 p-3.5 space-y-1 transition-colors hover:border-accent/40 hover:bg-muted/50"
            >
              <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <Sparkles className="h-3.5 w-3.5 text-accent" />
                <span>Tus conjuntos</span>
              </div>
              <p className="text-[11px] text-muted-foreground leading-snug">
                Arma combinaciones según clima y ocasión.
              </p>
            </Link>
            <Link
              href="/wardrobe/capsule"
              className="rounded-2xl border border-border/60 bg-muted/30 p-3.5 space-y-1 transition-colors hover:border-accent/40 hover:bg-muted/50"
            >
              <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <Shirt className="h-3.5 w-3.5 text-accent" />
                <span>Catálogo cápsula</span>
              </div>
              <p className="text-[11px] text-muted-foreground leading-snug">
                Agrega básicos reales a tu armario.
              </p>
            </Link>
          </div>

          <div className="flex flex-wrap items-center gap-y-2 gap-x-5 pt-4 border-t border-border/60 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5 text-accent" />
              Tus fotos se procesan de forma privada
            </span>
          </div>
        </BentoCard>

        {/* Bento Inteligencia y Salud del Armario */}
        <div className="lg:col-span-5 h-full">
          <WardrobeAnalyticsCard />
        </div>
      </section>

      {/* Espacio de Trabajo Principal del Armario */}
      <section aria-label="Contenido del armario">
        <WardrobeView />
      </section>
    </div>
  );
}
