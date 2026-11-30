import { createFileRoute } from "@tanstack/react-router";

export const Route = createFileRoute("/_app/app/ajustes")({
  component: () => (
    <div className="space-y-2">
      <h1 className="text-xl font-semibold tracking-tight">Ajustes</h1>
      <p className="text-sm text-muted-foreground">Horários e políticas (Fase D).</p>
    </div>
  ),
});
