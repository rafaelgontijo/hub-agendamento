import { createFileRoute } from "@tanstack/react-router";

export const Route = createFileRoute("/_app/app/handoffs")({
  component: () => (
    <div className="space-y-2">
      <h1 className="text-xl font-semibold tracking-tight">Atendimento Humano</h1>
      <p className="text-sm text-muted-foreground">Conversas pausadas (Fase D).</p>
    </div>
  ),
});
