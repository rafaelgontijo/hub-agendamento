import { createFileRoute } from "@tanstack/react-router";

export const Route = createFileRoute("/_app/app/catalogo")({
  component: () => (
    <div className="space-y-2">
      <h1 className="text-xl font-semibold tracking-tight">Catálogo & FAQ</h1>
      <p className="text-sm text-muted-foreground">Serviços, profissionais e FAQ (Fase D).</p>
    </div>
  ),
});
