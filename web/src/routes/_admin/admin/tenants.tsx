import { createFileRoute } from "@tanstack/react-router";

export const Route = createFileRoute("/_admin/admin/tenants")({
  component: () => (
    <div className="space-y-2">
      <h1 className="text-2xl font-semibold tracking-tight">Estabelecimentos</h1>
      <p className="text-sm text-muted-foreground">Gestão de tenants e WhatsApp (Fase D).</p>
    </div>
  ),
});
