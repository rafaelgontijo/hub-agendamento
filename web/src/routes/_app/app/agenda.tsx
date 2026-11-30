import { createFileRoute } from "@tanstack/react-router";

export const Route = createFileRoute("/_app/app/agenda")({
  component: () => (
    <div className="space-y-2">
      <h1 className="text-xl font-semibold tracking-tight">Agenda do Dia</h1>
      <p className="text-sm text-muted-foreground">Agenda mobile-first (Fase D).</p>
    </div>
  ),
});
