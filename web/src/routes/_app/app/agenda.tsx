import { useState, type FormEvent } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import {
  Ban,
  CalendarPlus,
  Check,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Clock,
  Loader2,
  Trash2,
  X,
} from "lucide-react";
import {
  getListAppointmentsApiV1AppAppointmentsGetQueryKey,
  getListBlocksApiV1AppBlocksGetQueryKey,
  useCreateAppointmentApiV1AppAppointmentsPost,
  useCreateQuickBlockApiV1AppBlocksPost,
  useDeleteBlockApiV1AppBlocksBlockIdDelete,
  useListAppointmentsApiV1AppAppointmentsGet,
  useListBlocksApiV1AppBlocksGet,
  useUpdateAppointmentStatusApiV1AppAppointmentsAppointmentIdStatusPatch,
} from "@/api/generated/app-agenda/app-agenda";
import {
  useListProfessionalsApiV1AppProfessionalsGet,
  useListServicesApiV1AppServicesGet,
} from "@/api/generated/app-catalog/app-catalog";
import type {
  AppointmentResponse,
  AppointmentStatusUpdateRequestStatus,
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
import {
  APPOINTMENT_STATUS_META,
  combineLocalDateTimeIso,
  extractErrorMessage,
  formatCents,
  formatDateShort,
  formatTimeHm,
  shiftDateString,
  toLocalDateString,
} from "@/lib/format";

export const Route = createFileRoute("/_app/app/agenda")({
  component: AgendaPage,
});

function AgendaPage() {
  const queryClient = useQueryClient();
  const [todayStr] = useState(() => toLocalDateString(new Date()));
  const tomorrowStr = shiftDateString(todayStr, 1);

  const [selectedDate, setSelectedDate] = useState(todayStr);
  const [selectedProfId, setSelectedProfId] = useState<string | null>(null);
  const [walkInOpen, setWalkInOpen] = useState(false);
  const [blockOpen, setBlockOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const appointmentParams = {
    date: selectedDate,
    professional_id: selectedProfId ?? undefined,
  };
  const blockParams = {
    date: selectedDate,
    professional_id: selectedProfId ?? undefined,
  };

  const { data: appointments = [], isLoading: loadingAppts } =
    useListAppointmentsApiV1AppAppointmentsGet(appointmentParams);
  const { data: blocks = [] } = useListBlocksApiV1AppBlocksGet(blockParams);
  const { data: professionals = [] } = useListProfessionalsApiV1AppProfessionalsGet({
    active_only: true,
  });
  const { data: services = [] } = useListServicesApiV1AppServicesGet({
    active_only: true,
  });

  const profNameById = new Map(professionals.map((p) => [p.id, p.name]));

  const appointmentsQueryKey =
    getListAppointmentsApiV1AppAppointmentsGetQueryKey(appointmentParams);

  // Optimistic update on appointment status changes for instant mobile responsiveness
  const statusMutation =
    useUpdateAppointmentStatusApiV1AppAppointmentsAppointmentIdStatusPatch({
      mutation: {
        onMutate: async (variables) => {
          setActionError(null);
          await queryClient.cancelQueries({ queryKey: appointmentsQueryKey });
          const previous =
            queryClient.getQueryData<AppointmentResponse[]>(appointmentsQueryKey);
          queryClient.setQueryData<AppointmentResponse[]>(
            appointmentsQueryKey,
            (old) =>
              old?.map((item) =>
                item.id === variables.appointmentId
                  ? { ...item, status: variables.data.status }
                  : item,
              ) ?? [],
          );
          return { previous };
        },
        onError: (err, _variables, context) => {
          const ctx = context as { previous?: AppointmentResponse[] } | undefined;
          if (ctx?.previous) {
            queryClient.setQueryData(appointmentsQueryKey, ctx.previous);
          }
          setActionError(extractErrorMessage(err, "Erro ao atualizar status."));
        },
        onSettled: async () => {
          await queryClient.invalidateQueries({ queryKey: appointmentsQueryKey });
        },
      },
    });

  const deleteBlockMutation = useDeleteBlockApiV1AppBlocksBlockIdDelete({
    mutation: {
      onSuccess: async () => {
        await queryClient.invalidateQueries({
          queryKey: getListBlocksApiV1AppBlocksGetQueryKey(blockParams),
        });
      },
      onError: (err) => {
        setActionError(extractErrorMessage(err, "Erro ao remover bloqueio."));
      },
    },
  });

  function updateStatus(
    appointmentId: string,
    nextStatus: AppointmentStatusUpdateRequestStatus,
  ) {
    statusMutation.mutate({
      appointmentId,
      data: { status: nextStatus },
    });
  }

  return (
    <div className="space-y-4">
      {/* Quick Date Selector */}
      <div className="space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="icon-sm"
              aria-label="Dia anterior"
              onClick={() => setSelectedDate((d) => shiftDateString(d, -1))}
            >
              <ChevronLeft className="size-4" />
            </Button>
            <Button
              variant={selectedDate === todayStr ? "default" : "outline"}
              size="sm"
              onClick={() => setSelectedDate(todayStr)}
            >
              Hoje
            </Button>
            <Button
              variant={selectedDate === tomorrowStr ? "default" : "outline"}
              size="sm"
              onClick={() => setSelectedDate(tomorrowStr)}
            >
              Amanhã
            </Button>
            <Button
              variant="outline"
              size="icon-sm"
              aria-label="Próximo dia"
              onClick={() => setSelectedDate((d) => shiftDateString(d, 1))}
            >
              <ChevronRight className="size-4" />
            </Button>
          </div>

          <Input
            type="date"
            value={selectedDate}
            onChange={(e) => {
              if (e.target.value) setSelectedDate(e.target.value);
            }}
            className="w-36 text-xs"
          />
        </div>

        {/* Professional filter pills */}
        {professionals.length > 0 && (
          <div className="flex gap-1.5 overflow-x-auto pb-1">
            <Button
              size="xs"
              variant={selectedProfId === null ? "default" : "outline"}
              onClick={() => setSelectedProfId(null)}
            >
              Todos
            </Button>
            {professionals.map((pro) => (
              <Button
                key={pro.id}
                size="xs"
                variant={selectedProfId === pro.id ? "default" : "outline"}
                onClick={() => setSelectedProfId(pro.id)}
              >
                {pro.name}
              </Button>
            ))}
          </div>
        )}
      </div>

      {/* 2-tap primary actions */}
      <div className="grid grid-cols-2 gap-2.5">
        <Button size="lg" className="w-full" onClick={() => setWalkInOpen(true)}>
          <CalendarPlus className="size-4" />
          Agendar Balcão
        </Button>
        <Button
          size="lg"
          variant="outline"
          className="w-full"
          onClick={() => setBlockOpen(true)}
        >
          <Ban className="size-4" />
          Bloquear Horário
        </Button>
      </div>

      {actionError && (
        <p className="rounded-lg bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {actionError}
        </p>
      )}

      {/* Blocks of the day */}
      {blocks.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Bloqueios em {formatDateShort(selectedDate)}
          </p>
          {blocks.map((blk) => (
            <Card key={blk.id} className="border-dashed bg-muted/40">
              <CardContent className="flex items-center justify-between gap-3 py-3">
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2 text-sm font-medium">
                    <Clock className="size-3.5 text-muted-foreground" />
                    <span>
                      {formatTimeHm(blk.starts_at)} – {formatTimeHm(blk.ends_at)}
                    </span>
                    <Badge variant="outline">
                      {profNameById.get(blk.professional_id) ?? "Profissional"}
                    </Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {blk.reason || "Horário bloqueado"}
                  </p>
                </div>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Remover bloqueio"
                  onClick={() => deleteBlockMutation.mutate({ blockId: blk.id })}
                >
                  <Trash2 className="size-4 text-muted-foreground" />
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Appointments timeline */}
      <div className="space-y-2.5">
        <div className="flex items-center justify-between">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Agenda • {formatDateShort(selectedDate)}
          </p>
          <span className="text-xs text-muted-foreground">
            {appointments.length} agendamento(s)
          </span>
        </div>

        {loadingAppts ? (
          <div className="flex items-center justify-center py-12 text-sm text-muted-foreground">
            <Loader2 className="mr-2 size-4 animate-spin" />
            Carregando agenda...
          </div>
        ) : appointments.length === 0 ? (
          <Card>
            <CardContent className="py-10 text-center">
              <p className="text-sm font-medium">Nenhum agendamento neste dia</p>
              <p className="mt-1 text-xs text-muted-foreground">
                Use &ldquo;Agendar Balcão&rdquo; para encaixar um cliente rapidamente.
              </p>
            </CardContent>
          </Card>
        ) : (
          appointments.map((appt) => {
            const statusMeta = APPOINTMENT_STATUS_META[appt.status] ?? {
              label: appt.status,
              variant: "secondary" as const,
            };
            const canAct =
              appt.status === "scheduled" || appt.status === "confirmed";

            return (
              <Card
                key={appt.id}
                className={appt.status === "cancelled" ? "opacity-60" : undefined}
              >
                <CardContent className="space-y-3 py-3.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2">
                        <span className="text-base font-semibold tabular-nums">
                          {formatTimeHm(appt.starts_at)} – {formatTimeHm(appt.ends_at)}
                        </span>
                        <Badge variant={statusMeta.variant}>{statusMeta.label}</Badge>
                      </div>
                      <p className="text-sm font-medium">
                        {appt.customer_name || appt.customer_phone || "Cliente"}
                      </p>
                      {appt.customer_phone && appt.customer_name && (
                        <p className="text-xs text-muted-foreground">
                          {appt.customer_phone}
                        </p>
                      )}
                    </div>

                    <span className="text-sm font-semibold">
                      {formatCents(appt.total_price_cents)}
                    </span>
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    {appt.items.map((item) => (
                      <Badge key={item.id} variant="secondary" className="font-normal">
                        {item.service_name ?? "Serviço"}
                        {item.professional_name ? ` • ${item.professional_name}` : ""}
                      </Badge>
                    ))}
                  </div>

                  {canAct && (
                    <div className="flex gap-2 pt-1">
                      {appt.status === "scheduled" && (
                        <Button
                          size="sm"
                          variant="secondary"
                          className="flex-1"
                          onClick={() => updateStatus(appt.id, "confirmed")}
                        >
                          <Check className="size-3.5" />
                          Confirmar
                        </Button>
                      )}
                      <Button
                        size="sm"
                        className="flex-1"
                        onClick={() => updateStatus(appt.id, "completed")}
                      >
                        <CheckCheck className="size-3.5" />
                        Concluir
                      </Button>
                      <Button
                        size="sm"
                        variant="destructive"
                        aria-label="Cancelar agendamento"
                        onClick={() => updateStatus(appt.id, "cancelled")}
                      >
                        <X className="size-3.5" />
                      </Button>
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })
        )}
      </div>

      {/* Walk-in Booking Bottom Drawer */}
      <WalkInBookingDrawer
        open={walkInOpen}
        onOpenChange={setWalkInOpen}
        selectedDate={selectedDate}
        services={services}
        professionals={professionals}
        onBooked={async () => {
          await queryClient.invalidateQueries({ queryKey: appointmentsQueryKey });
        }}
      />

      {/* Quick Block Bottom Drawer */}
      <QuickBlockDrawer
        open={blockOpen}
        onOpenChange={setBlockOpen}
        selectedDate={selectedDate}
        professionals={professionals}
        onCreated={async () => {
          await queryClient.invalidateQueries({
            queryKey: getListBlocksApiV1AppBlocksGetQueryKey(blockParams),
          });
        }}
      />
    </div>
  );
}

function WalkInBookingDrawer({
  open,
  onOpenChange,
  selectedDate,
  services,
  professionals,
  onBooked,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  selectedDate: string;
  services: { id: string; name: string; price_cents: number; duration_minutes: number }[];
  professionals: { id: string; name: string }[];
  onBooked: () => Promise<void>;
}) {
  const [customerName, setCustomerName] = useState("");
  const [customerPhone, setCustomerPhone] = useState("");
  const [selectedServiceIds, setSelectedServiceIds] = useState<string[]>([]);
  const [professionalId, setProfessionalId] = useState("");
  const [startTime, setStartTime] = useState("10:00");
  const [notes, setNotes] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const createMutation = useCreateAppointmentApiV1AppAppointmentsPost({
    mutation: {
      onSuccess: async () => {
        setErrorMsg(null);
        setCustomerName("");
        setCustomerPhone("");
        setSelectedServiceIds([]);
        setNotes("");
        await onBooked();
        onOpenChange(false);
      },
      onError: (err) => {
        setErrorMsg(extractErrorMessage(err, "Horário indisponível ou inválido."));
      },
    },
  });

  function toggleService(id: string) {
    setSelectedServiceIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  }

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (selectedServiceIds.length === 0) {
      setErrorMsg("Selecione ao menos um serviço.");
      return;
    }
    setErrorMsg(null);
    createMutation.mutate({
      data: {
        customer_name: customerName.trim() || null,
        customer_phone: customerPhone.trim(),
        starts_at: combineLocalDateTimeIso(selectedDate, startTime),
        items: selectedServiceIds.map((serviceId) => ({
          service_id: serviceId,
          professional_id: professionalId || null,
        })),
        notes: notes.trim() || null,
      },
    });
  }

  return (
    <Drawer open={open} onOpenChange={onOpenChange} showSwipeHandle>
      <DrawerContent>
        <DrawerHeader>
          <DrawerTitle>Agendamento de Balcão</DrawerTitle>
          <DrawerDescription>
            Data: {formatDateShort(selectedDate)} • Trava anti-double-booking ativa.
          </DrawerDescription>
        </DrawerHeader>

        <form onSubmit={handleSubmit} className="space-y-3 overflow-y-auto p-4">
          <div className="grid grid-cols-2 gap-2.5">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Cliente</label>
              <Input
                value={customerName}
                onChange={(e) => setCustomerName(e.target.value)}
                placeholder="Nome do cliente"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">WhatsApp</label>
              <Input
                value={customerPhone}
                onChange={(e) => setCustomerPhone(e.target.value)}
                placeholder="+5511999990000"
                required
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">
              Serviços (toque para selecionar)
            </label>
            <div className="flex flex-wrap gap-1.5">
              {services.map((svc) => {
                const active = selectedServiceIds.includes(svc.id);
                return (
                  <Button
                    key={svc.id}
                    type="button"
                    size="sm"
                    variant={active ? "default" : "outline"}
                    onClick={() => toggleService(svc.id)}
                  >
                    {svc.name} • {formatCents(svc.price_cents)}
                  </Button>
                );
              })}
              {services.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  Cadastre serviços primeiro na aba Serviços.
                </p>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Profissional</label>
              <select
                value={professionalId}
                onChange={(e) => setProfessionalId(e.target.value)}
                className="h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring"
              >
                <option value="">Qualquer disponível</option>
                {professionals.map((pro) => (
                  <option key={pro.id} value={pro.id}>
                    {pro.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Horário</label>
              <Input
                type="time"
                value={startTime}
                onChange={(e) => setStartTime(e.target.value)}
                required
              />
            </div>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">
              Observação (opcional)
            </label>
            <Input
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Ex: Cliente recorrente"
            />
          </div>

          {errorMsg && (
            <p className="rounded-lg bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {errorMsg}
            </p>
          )}

          <DrawerFooter className="px-0 pb-0">
            <Button type="submit" size="lg" disabled={createMutation.isPending}>
              {createMutation.isPending ? (
                <>
                  <Loader2 className="size-4 animate-spin" />
                  Salvando...
                </>
              ) : (
                "Confirmar Agendamento"
              )}
            </Button>
          </DrawerFooter>
        </form>
      </DrawerContent>
    </Drawer>
  );
}

function QuickBlockDrawer({
  open,
  onOpenChange,
  selectedDate,
  professionals,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  selectedDate: string;
  professionals: { id: string; name: string }[];
  onCreated: () => Promise<void>;
}) {
  const [professionalId, setProfessionalId] = useState("");
  const [startTime, setStartTime] = useState("12:00");
  const [endTime, setEndTime] = useState("13:00");
  const [reason, setReason] = useState("Almoço");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const effectiveProfId = professionalId || professionals[0]?.id || "";

  const createBlockMutation = useCreateQuickBlockApiV1AppBlocksPost({
    mutation: {
      onSuccess: async () => {
        setErrorMsg(null);
        await onCreated();
        onOpenChange(false);
      },
      onError: (err) => {
        setErrorMsg(extractErrorMessage(err, "Erro ao criar bloqueio."));
      },
    },
  });

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!effectiveProfId) {
      setErrorMsg("Cadastre ao menos um profissional primeiro.");
      return;
    }
    setErrorMsg(null);
    createBlockMutation.mutate({
      data: {
        professional_id: effectiveProfId,
        starts_at: combineLocalDateTimeIso(selectedDate, startTime),
        ends_at: combineLocalDateTimeIso(selectedDate, endTime),
        reason: reason.trim() || null,
      },
    });
  }

  return (
    <Drawer open={open} onOpenChange={onOpenChange} showSwipeHandle>
      <DrawerContent>
        <DrawerHeader>
          <DrawerTitle>Bloquear Horário</DrawerTitle>
          <DrawerDescription>
            Impede novos agendamentos do bot e do balcão em {formatDateShort(selectedDate)}.
          </DrawerDescription>
        </DrawerHeader>

        <form onSubmit={handleSubmit} className="space-y-3 overflow-y-auto p-4">
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">Profissional</label>
            <select
              value={effectiveProfId}
              onChange={(e) => setProfessionalId(e.target.value)}
              className="h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring"
              required
            >
              {professionals.map((pro) => (
                <option key={pro.id} value={pro.id}>
                  {pro.name}
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Início</label>
              <Input
                type="time"
                value={startTime}
                onChange={(e) => setStartTime(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Fim</label>
              <Input
                type="time"
                value={endTime}
                onChange={(e) => setEndTime(e.target.value)}
                required
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">Motivo</label>
            <div className="flex gap-1.5">
              {["Almoço", "Folga", "Imprevisto"].map((preset) => (
                <Button
                  key={preset}
                  type="button"
                  size="xs"
                  variant={reason === preset ? "default" : "outline"}
                  onClick={() => setReason(preset)}
                >
                  {preset}
                </Button>
              ))}
            </div>
            <Input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Motivo do bloqueio"
            />
          </div>

          {errorMsg && (
            <p className="rounded-lg bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {errorMsg}
            </p>
          )}

          <DrawerFooter className="px-0 pb-0">
            <Button type="submit" size="lg" disabled={createBlockMutation.isPending}>
              {createBlockMutation.isPending ? (
                <>
                  <Loader2 className="size-4 animate-spin" />
                  Bloqueando...
                </>
              ) : (
                "Confirmar Bloqueio"
              )}
            </Button>
          </DrawerFooter>
        </form>
      </DrawerContent>
    </Drawer>
  );
}
