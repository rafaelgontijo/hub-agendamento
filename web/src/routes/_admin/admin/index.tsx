import { Link, createFileRoute } from "@tanstack/react-router";
import {
  Activity,
  ArrowRight,
  Building2,
  CalendarCheck,
  PauseCircle,
  RefreshCw,
} from "lucide-react";
import { useGetAdminMetricsApiV1AdminMetricsGet } from "@/api/generated/admin/admin";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

export const Route = createFileRoute("/_admin/admin/")({
  component: AdminDashboardPage,
});

function AdminDashboardPage() {
  const { data, isLoading, isRefetching, refetch } =
    useGetAdminMetricsApiV1AdminMetricsGet();

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Visão Geral</h1>
          <p className="text-sm text-muted-foreground">
            Saúde operacional da plataforma e indicadores de estabelecimentos.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => refetch()}
            disabled={isRefetching}
          >
            <RefreshCw className={`size-4 ${isRefetching ? "animate-spin" : ""}`} />
            Atualizar
          </Button>
          <Link to="/admin/tenants">
            <Button size="sm">
              Gerenciar estabelecimentos
              <ArrowRight className="size-4" />
            </Button>
          </Link>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Tenants Ativos</CardDescription>
            <Building2 className="size-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-semibold">
              {isLoading ? "—" : (data?.active_tenants ?? 0)}
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              de {data?.total_tenants ?? 0} cadastrados
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Tenants Suspensos</CardDescription>
            <PauseCircle className="size-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-semibold">
              {isLoading ? "—" : (data?.suspended_tenants ?? 0)}
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              bloqueados para login e API
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Agendamentos no Mês</CardDescription>
            <CalendarCheck className="size-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-semibold">
              {isLoading ? "—" : (data?.monthly_appointments ?? 0)}
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              reservas ativas no mês corrente
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardDescription>Fila Redis / Taskiq</CardDescription>
            <Activity className="size-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <div className="flex items-center gap-2">
              <p className="text-3xl font-semibold">
                {isLoading ? "—" : (data?.queue_pending_messages ?? 0)}
              </p>
              <Badge
                variant={data?.redis_status === "ok" ? "default" : "destructive"}
              >
                {data?.redis_status === "ok" ? "Online" : "Erro"}
              </Badge>
            </div>
            <p className="mt-1 text-xs text-muted-foreground">
              eventos no stream `taskiq`
            </p>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Onboarding rápido</CardTitle>
          <CardDescription>
            Cadastre novos comércios, defina limites de plano e vincule o número oficial
            da WhatsApp Cloud API diretamente na aba de estabelecimentos.
          </CardDescription>
        </CardHeader>
      </Card>
    </div>
  );
}
