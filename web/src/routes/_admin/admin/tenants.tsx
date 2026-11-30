import { useState, type FormEvent } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import {
  Loader2,
  MessageSquare,
  Plus,
  Power,
  Search,
} from "lucide-react";
import {
  getGetAdminMetricsApiV1AdminMetricsGetQueryKey,
  getListAdminTenantsApiV1AdminTenantsGetQueryKey,
  useConfigureAdminTenantWhatsappApiV1AdminTenantsTenantIdWhatsappPut,
  useCreateAdminTenantApiV1AdminTenantsPost,
  useListAdminTenantsApiV1AdminTenantsGet,
  useUpdateAdminTenantApiV1AdminTenantsTenantIdPatch,
} from "@/api/generated/admin/admin";
import type {
  AdminTenantSummary,
  TenantCreateRequestPlan,
} from "@/api/generated/endpoints.schemas";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
} from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { extractErrorMessage } from "@/lib/format";

export const Route = createFileRoute("/_admin/admin/tenants")({
  component: AdminTenantsPage,
});

type StatusFilter = "all" | "active" | "suspended";

function AdminTenantsPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [createOpen, setCreateOpen] = useState(false);
  const [waTenant, setWaTenant] = useState<AdminTenantSummary | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const queryParams = {
    search: search.trim() || undefined,
    is_active:
      statusFilter === "all" ? undefined : statusFilter === "active",
  };

  const { data: tenants = [], isLoading } =
    useListAdminTenantsApiV1AdminTenantsGet(queryParams);

  const invalidateAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({
        queryKey: getListAdminTenantsApiV1AdminTenantsGetQueryKey(),
      }),
      queryClient.invalidateQueries({
        queryKey: getGetAdminMetricsApiV1AdminMetricsGetQueryKey(),
      }),
    ]);
  };

  const toggleStatusMutation = useUpdateAdminTenantApiV1AdminTenantsTenantIdPatch({
    mutation: {
      onSuccess: async () => {
        setActionError(null);
        await invalidateAll();
      },
      onError: (err) => {
        setActionError(extractErrorMessage(err, "Erro ao atualizar estabelecimento."));
      },
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Estabelecimentos</h1>
          <p className="text-sm text-muted-foreground">
            Onboarding de comércios, planos, suspensão e integração WhatsApp Cloud API.
          </p>
        </div>

        <Button onClick={() => setCreateOpen(true)}>
          <Plus className="size-4" />
          Novo Estabelecimento
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-56">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Buscar por nome ou slug..."
            className="pl-8"
          />
        </div>

        <div className="flex gap-1.5">
          {(
            [
              ["all", "Todos"],
              ["active", "Ativos"],
              ["suspended", "Suspensos"],
            ] as const
          ).map(([value, label]) => (
            <Button
              key={value}
              size="sm"
              variant={statusFilter === value ? "default" : "outline"}
              onClick={() => setStatusFilter(value)}
            >
              {label}
            </Button>
          ))}
        </div>
      </div>

      {actionError && (
        <p className="rounded-lg bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {actionError}
        </p>
      )}

      <Card>
        <CardContent className="p-0">
          {isLoading ? (
            <div className="flex items-center justify-center py-12 text-sm text-muted-foreground">
              <Loader2 className="mr-2 size-4 animate-spin" />
              Carregando estabelecimentos...
            </div>
          ) : tenants.length === 0 ? (
            <div className="py-12 text-center text-sm text-muted-foreground">
              Nenhum estabelecimento encontrado para os filtros selecionados.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b bg-muted/40 text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="px-4 py-3 font-medium">Estabelecimento</th>
                    <th className="px-4 py-3 font-medium">Plano & Limites</th>
                    <th className="px-4 py-3 font-medium">WhatsApp</th>
                    <th className="px-4 py-3 font-medium">Status</th>
                    <th className="px-4 py-3 text-right font-medium">Ações</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {tenants.map((tenant) => (
                    <tr key={tenant.id} className="hover:bg-muted/20">
                      <td className="px-4 py-3">
                        <p className="font-medium">{tenant.name}</p>
                        <p className="text-xs text-muted-foreground">
                          /{tenant.slug} • {tenant.business_type}
                        </p>
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant="outline" className="uppercase">
                          {tenant.plan}
                        </Badge>
                        <p className="mt-1 text-xs text-muted-foreground">
                          até {tenant.max_professionals} prof. •{" "}
                          {tenant.max_monthly_appointments
                            ? `${tenant.max_monthly_appointments} agend./mês`
                            : "ilimitado"}
                        </p>
                      </td>
                      <td className="px-4 py-3">
                        {tenant.whatsapp ? (
                          <div className="space-y-0.5">
                            <Badge
                              variant={
                                tenant.whatsapp.is_active ? "default" : "secondary"
                              }
                            >
                              {tenant.whatsapp.is_active ? "Conectado" : "Pausado"}
                            </Badge>
                            <p className="font-mono text-xs text-muted-foreground">
                              {tenant.whatsapp.phone_number_id}
                            </p>
                          </div>
                        ) : (
                          <Badge variant="secondary">Não configurado</Badge>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={tenant.is_active ? "default" : "destructive"}>
                          {tenant.is_active ? "Ativo" : "Suspenso"}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex justify-end gap-2">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setWaTenant(tenant)}
                          >
                            <MessageSquare className="size-3.5" />
                            WhatsApp
                          </Button>
                          <Button
                            size="sm"
                            variant={tenant.is_active ? "destructive" : "secondary"}
                            disabled={toggleStatusMutation.isPending}
                            onClick={() =>
                              toggleStatusMutation.mutate({
                                tenantId: tenant.id,
                                data: { is_active: !tenant.is_active },
                              })
                            }
                          >
                            <Power className="size-3.5" />
                            {tenant.is_active ? "Suspender" : "Ativar"}
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <CreateTenantDrawer
        open={createOpen}
        onOpenChange={setCreateOpen}
        onCreated={invalidateAll}
      />

      <WhatsAppConfigDrawer
        tenant={waTenant}
        onClose={() => setWaTenant(null)}
        onSaved={invalidateAll}
      />
    </div>
  );
}

function CreateTenantDrawer({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: () => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [businessType, setBusinessType] = useState("barbershop");
  const [plan, setPlan] = useState<TenantCreateRequestPlan>("starter");
  const [maxPros, setMaxPros] = useState("5");
  const [maxMonthly, setMaxMonthly] = useState("");
  const [ownerName, setOwnerName] = useState("");
  const [ownerEmail, setOwnerEmail] = useState("");
  const [ownerPassword, setOwnerPassword] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const createMutation = useCreateAdminTenantApiV1AdminTenantsPost({
    mutation: {
      onSuccess: async () => {
        setName("");
        setSlug("");
        setOwnerName("");
        setOwnerEmail("");
        setOwnerPassword("");
        setErrorMsg(null);
        await onCreated();
        onOpenChange(false);
      },
      onError: (err) => setErrorMsg(extractErrorMessage(err, "Erro ao criar estabelecimento.")),
    },
  });

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    createMutation.mutate({
      data: {
        name: name.trim(),
        slug: slug.trim().toLowerCase(),
        business_type: businessType,
        plan,
        max_professionals: Number.parseInt(maxPros, 10) || 5,
        max_monthly_appointments: maxMonthly.trim()
          ? Number.parseInt(maxMonthly, 10)
          : null,
        owner_full_name: ownerName.trim(),
        owner_email: ownerEmail.trim(),
        owner_password: ownerPassword,
      },
    });
  }

  return (
    <Drawer open={open} onOpenChange={onOpenChange} swipeDirection="right">
      <DrawerContent>
        <DrawerHeader>
          <DrawerTitle>Novo Estabelecimento</DrawerTitle>
          <DrawerDescription>
            Cria o comércio e o usuário proprietário inicial em uma única transação.
          </DrawerDescription>
        </DrawerHeader>

        <form onSubmit={handleSubmit} className="space-y-3 overflow-y-auto p-4">
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">Nome</label>
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Barbearia Alpha"
              required
            />
          </div>
          <div className="grid grid-cols-2 gap-2.5">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Slug</label>
              <Input
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                placeholder="barbearia-alpha"
                required
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Segmento</label>
              <select
                value={businessType}
                onChange={(e) => setBusinessType(e.target.value)}
                className="h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring"
              >
                <option value="barbershop">Barbearia</option>
                <option value="salon">Salão de Beleza</option>
                <option value="aesthetics">Estética</option>
                <option value="physiotherapy">Fisioterapia</option>
                <option value="general">Geral</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Plano</label>
              <select
                value={plan}
                onChange={(e) => setPlan(e.target.value as TenantCreateRequestPlan)}
                className="h-8 w-full rounded-lg border border-input bg-transparent px-2 text-sm outline-none focus-visible:border-ring"
              >
                <option value="starter">Starter</option>
                <option value="pro">Pro</option>
                <option value="enterprise">Enterprise</option>
              </select>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Máx. Prof.</label>
              <Input
                type="number"
                min={1}
                value={maxPros}
                onChange={(e) => setMaxPros(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Agend./mês</label>
              <Input
                type="number"
                min={1}
                value={maxMonthly}
                onChange={(e) => setMaxMonthly(e.target.value)}
                placeholder="Ilimit."
              />
            </div>
          </div>

          <div className="border-t pt-3">
            <p className="mb-2 text-xs font-semibold text-muted-foreground">
              Proprietário (Owner)
            </p>
            <div className="space-y-2.5">
              <Input
                value={ownerName}
                onChange={(e) => setOwnerName(e.target.value)}
                placeholder="Nome completo"
                required
              />
              <Input
                type="email"
                value={ownerEmail}
                onChange={(e) => setOwnerEmail(e.target.value)}
                placeholder="dono@barbearia.com"
                required
              />
              <Input
                type="password"
                minLength={8}
                value={ownerPassword}
                onChange={(e) => setOwnerPassword(e.target.value)}
                placeholder="Senha inicial (mín. 8 caracteres)"
                required
              />
            </div>
          </div>

          {errorMsg && (
            <p className="rounded-lg bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {errorMsg}
            </p>
          )}

          <DrawerFooter className="px-0 pb-0">
            <Button type="submit" size="lg" disabled={createMutation.isPending}>
              {createMutation.isPending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                "Criar Estabelecimento"
              )}
            </Button>
          </DrawerFooter>
        </form>
      </DrawerContent>
    </Drawer>
  );
}

function WhatsAppConfigDrawer({
  tenant,
  onClose,
  onSaved,
}: {
  tenant: AdminTenantSummary | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [syncedTenantId, setSyncedTenantId] = useState<string | null>(null);
  const [phoneNumberId, setPhoneNumberId] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [flowId, setFlowId] = useState("");
  const [isActive, setIsActive] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (tenant && tenant.id !== syncedTenantId) {
    setSyncedTenantId(tenant.id);
    setPhoneNumberId(tenant.whatsapp?.phone_number_id ?? "");
    setDisplayName(tenant.whatsapp?.display_name ?? tenant.name);
    setFlowId(tenant.whatsapp?.whatsapp_flow_id ?? "");
    setIsActive(tenant.whatsapp?.is_active ?? true);
    setErrorMsg(null);
  }

  const configureMutation =
    useConfigureAdminTenantWhatsappApiV1AdminTenantsTenantIdWhatsappPut({
      mutation: {
        onSuccess: async () => {
          setErrorMsg(null);
          await onSaved();
          onClose();
        },
        onError: (err) => setErrorMsg(extractErrorMessage(err, "Erro ao salvar WhatsApp.")),
      },
    });

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!tenant) return;
    configureMutation.mutate({
      tenantId: tenant.id,
      data: {
        phone_number_id: phoneNumberId.trim(),
        display_name: displayName.trim() || null,
        whatsapp_flow_id: flowId.trim() || null,
        is_active: isActive,
      },
    });
  }

  return (
    <Drawer
      open={tenant !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      swipeDirection="right"
    >
      <DrawerContent>
        <DrawerHeader>
          <DrawerTitle>WhatsApp Cloud API</DrawerTitle>
          <DrawerDescription>{tenant?.name}</DrawerDescription>
        </DrawerHeader>

        <form onSubmit={handleSubmit} className="space-y-3 p-4">
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">
              Phone Number ID (Meta)
            </label>
            <Input
              value={phoneNumberId}
              onChange={(e) => setPhoneNumberId(e.target.value)}
              placeholder="100200300400500"
              required
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">Nome de exibição</label>
            <Input
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="Barbearia Alpha"
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">
              WhatsApp Flow ID (opcional)
            </label>
            <Input
              value={flowId}
              onChange={(e) => setFlowId(e.target.value)}
              placeholder="ID do Flow publicado na Meta"
            />
          </div>
          <label className="flex items-center gap-2 text-xs font-medium">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
              className="size-4 rounded border-input"
            />
            Integração ativa para receber webhooks
          </label>

          {errorMsg && (
            <p className="rounded-lg bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {errorMsg}
            </p>
          )}

          <DrawerFooter className="px-0 pb-0">
            <Button type="submit" size="lg" disabled={configureMutation.isPending}>
              {configureMutation.isPending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                "Salvar Integração"
              )}
            </Button>
          </DrawerFooter>
        </form>
      </DrawerContent>
    </Drawer>
  );
}
