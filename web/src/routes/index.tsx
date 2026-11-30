import { createFileRoute } from "@tanstack/react-router";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export const Route = createFileRoute("/")({
  component: DashboardPage,
});

function DashboardPage() {
  return (
    <main className="mx-auto max-w-md p-4">
      <Card>
        <CardHeader>
          <CardTitle>Painel de Agenda</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-sm text-muted-foreground">
            Frontend pronto com TanStack Router, TanStack Query, shadcn/ui e OpenAPI.
          </p>
          <Button className="w-full">Novo bloqueio de horário</Button>
        </CardContent>
      </Card>
    </main>
  );
}
