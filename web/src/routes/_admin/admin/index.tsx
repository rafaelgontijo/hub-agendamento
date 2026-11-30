import { createFileRoute } from "@tanstack/react-router";

export const Route = createFileRoute("/_admin/admin/")({
  component: () => (
    <div className="space-y-2">
      <h1 className="text-2xl font-semibold tracking-tight">Visão Geral</h1>
      <p className="text-sm text-muted-foreground">Métricas globais do SaaS (Fase D).</p>
    </div>
  ),
});
