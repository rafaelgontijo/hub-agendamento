import { useState, type FormEvent } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { CalendarOff, Loader2, Plus, Save, Trash2 } from "lucide-react";
import {
  getGetMyTenantApiV1AppTenantGetQueryKey,
  getListBusinessHoursApiV1AppBusinessHoursGetQueryKey,
  getListHolidaysApiV1AppHolidaysGetQueryKey,
  useCreateHolidayApiV1AppHolidaysPost,
  useDeleteHolidayApiV1AppHolidaysHolidayIdDelete,
  useGetMyTenantApiV1AppTenantGet,
  useListBusinessHoursApiV1AppBusinessHoursGet,
  useListHolidaysApiV1AppHolidaysGet,
  useReplaceBusinessHoursApiV1AppBusinessHoursPut,
  useUpdateMyTenantApiV1AppTenantPatch,
} from "@/api/generated/app-settings/app-settings";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { WEEKDAY_LABELS, extractErrorMessage } from "@/lib/format";

export const Route = createFileRoute("/_app/app/ajustes")({
  component: AjustesPage,
});

interface DayHourRow {
  day_of_week: number;
  open: boolean;
  start_time: string;
  end_time: string;
}

function defaultWeek(): DayHourRow[] {
  return WEEKDAY_LABELS.map((_, idx) => ({
    day_of_week: idx,
    open: idx < 6,
    start_time: "09:00",
    end_time: "18:00",
  }));
}

function AjustesPage() {
  const { user } = Route.useRouteContext();
  const isOwner = user.role === "owner";

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold leading-tight">Ajustes do Estabelecimento</h1>
        <p className="text-xs text-muted-foreground">
          Informações que alimentam o chatbot, horários de funcionamento e feriados.
        </p>
      </div>

      {!isOwner && (
        <p className="rounded-lg bg-muted px-3 py-2 text-xs text-muted-foreground">
          Apenas o proprietário pode salvar alterações de configuração.
        </p>
      )}

      <TenantProfileCard isOwner={isOwner} />
      <BusinessHoursCard isOwner={isOwner} />
      <HolidaysCard isOwner={isOwner} />
    </div>
  );
}

function TenantProfileCard({ isOwner }: { isOwner: boolean }) {
  const queryClient = useQueryClient();
  const { data: tenant } = useGetMyTenantApiV1AppTenantGet();

  const [syncedId, setSyncedId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [address, setAddress] = useState("");
  const [slotStep, setSlotStep] = useState("15");
  const [minCancelHours, setMinCancelHours] = useState("2");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (tenant && tenant.id !== syncedId) {
    setSyncedId(tenant.id);
    setName(tenant.name);
    setPhone(tenant.phone ?? "");
    setAddress(tenant.address ?? "");
    setSlotStep(String(tenant.slot_step_minutes));
    setMinCancelHours(String(tenant.min_cancellation_hours));
  }

  const updateMutation = useUpdateMyTenantApiV1AppTenantPatch({
    mutation: {
      onSuccess: async () => {
        setErrorMsg(null);
        setFeedback("Dados salvos com sucesso!");
        await queryClient.invalidateQueries({
          queryKey: getGetMyTenantApiV1AppTenantGetQueryKey(),
        });
      },
      onError: (err) => {
        setFeedback(null);
        setErrorMsg(extractErrorMessage(err, "Erro ao salvar alterações."));
      },
    },
  });

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setFeedback(null);
    updateMutation.mutate({
      data: {
        name: name.trim(),
        phone: phone.trim() || null,
        address: address.trim() || null,
        slot_step_minutes: Number.parseInt(slotStep, 10) || 15,
        min_cancellation_hours: Number.parseInt(minCancelHours, 10) || 0,
      },
    });
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Perfil & Políticas</CardTitle>
        <CardDescription>Endereço, contato e antecedência mínima de cancelamento.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">Nome</label>
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={!isOwner}
              required
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">Telefone</label>
            <Input
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="(11) 99999-0000"
              disabled={!isOwner}
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">Endereço</label>
            <Input
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="Rua Exemplo, 123 — Centro"
              disabled={!isOwner}
            />
          </div>
          <div className="grid grid-cols-2 gap-2.5">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">
                Intervalo slots (min)
              </label>
              <Input
                type="number"
                min={5}
                max={120}
                value={slotStep}
                onChange={(e) => setSlotStep(e.target.value)}
                disabled={!isOwner}
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">
                Antecedência cancel. (h)
              </label>
              <Input
                type="number"
                min={0}
                max={168}
                value={minCancelHours}
                onChange={(e) => setMinCancelHours(e.target.value)}
                disabled={!isOwner}
              />
            </div>
          </div>

          {feedback && <p className="text-xs text-primary">{feedback}</p>}
          {errorMsg && <p className="text-xs text-destructive">{errorMsg}</p>}

          {isOwner && (
            <Button type="submit" className="w-full" disabled={updateMutation.isPending}>
              {updateMutation.isPending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <>
                  <Save className="size-4" />
                  Salvar Perfil
                </>
              )}
            </Button>
          )}
        </form>
      </CardContent>
    </Card>
  );
}

function BusinessHoursCard({ isOwner }: { isOwner: boolean }) {
  const queryClient = useQueryClient();
  const { data: hours } = useListBusinessHoursApiV1AppBusinessHoursGet();

  const [rows, setRows] = useState<DayHourRow[]>(defaultWeek);
  const [hydrated, setHydrated] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (hours && !hydrated) {
    setHydrated(true);
    if (hours.length > 0) {
      const byDay = new Map(hours.map((h) => [h.day_of_week, h]));
      setRows(
        WEEKDAY_LABELS.map((_, idx) => {
          const found = byDay.get(idx);
          return {
            day_of_week: idx,
            open: Boolean(found),
            start_time: found ? found.start_time.slice(0, 5) : "09:00",
            end_time: found ? found.end_time.slice(0, 5) : "18:00",
          };
        }),
      );
    }
  }

  const saveMutation = useReplaceBusinessHoursApiV1AppBusinessHoursPut({
    mutation: {
      onSuccess: async () => {
        setErrorMsg(null);
        setFeedback("Horários atualizados!");
        await queryClient.invalidateQueries({
          queryKey: getListBusinessHoursApiV1AppBusinessHoursGetQueryKey(),
        });
      },
      onError: (err) => {
        setFeedback(null);
        setErrorMsg(extractErrorMessage(err, "Erro ao salvar horários."));
      },
    },
  });

  function updateRow(idx: number, patch: Partial<DayHourRow>) {
    setRows((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  }

  function handleSave(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setFeedback(null);
    const payload = rows
      .filter((r) => r.open)
      .map((r) => ({
        day_of_week: r.day_of_week,
        start_time: `${r.start_time}:00`,
        end_time: `${r.end_time}:00`,
      }));
    saveMutation.mutate({ data: payload });
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Horário de Funcionamento</CardTitle>
        <CardDescription>Grade semanal padrão para cálculo de horários livres.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSave} className="space-y-2.5">
          {rows.map((row, idx) => (
            <div
              key={row.day_of_week}
              className="flex items-center justify-between gap-2 text-xs"
            >
              <label className="flex w-24 items-center gap-2 font-medium">
                <input
                  type="checkbox"
                  checked={row.open}
                  disabled={!isOwner}
                  onChange={(e) => updateRow(idx, { open: e.target.checked })}
                  className="size-4 rounded border-input"
                />
                {WEEKDAY_LABELS[row.day_of_week]}
              </label>

              {row.open ? (
                <div className="flex items-center gap-1.5">
                  <Input
                    type="time"
                    value={row.start_time}
                    disabled={!isOwner}
                    onChange={(e) => updateRow(idx, { start_time: e.target.value })}
                    className="h-7 w-24 px-1.5 text-xs"
                  />
                  <span className="text-muted-foreground">às</span>
                  <Input
                    type="time"
                    value={row.end_time}
                    disabled={!isOwner}
                    onChange={(e) => updateRow(idx, { end_time: e.target.value })}
                    className="h-7 w-24 px-1.5 text-xs"
                  />
                </div>
              ) : (
                <span className="text-muted-foreground">Fechado</span>
              )}
            </div>
          ))}

          {feedback && <p className="text-xs text-primary">{feedback}</p>}
          {errorMsg && <p className="text-xs text-destructive">{errorMsg}</p>}

          {isOwner && (
            <Button
              type="submit"
              variant="secondary"
              className="mt-2 w-full"
              disabled={saveMutation.isPending}
            >
              {saveMutation.isPending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                "Salvar Horários"
              )}
            </Button>
          )}
        </form>
      </CardContent>
    </Card>
  );
}

function HolidaysCard({ isOwner }: { isOwner: boolean }) {
  const queryClient = useQueryClient();
  const { data: holidays = [] } = useListHolidaysApiV1AppHolidaysGet();
  const [holidayDate, setHolidayDate] = useState("");
  const [name, setName] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const invalidate = () =>
    queryClient.invalidateQueries({
      queryKey: getListHolidaysApiV1AppHolidaysGetQueryKey(),
    });

  const createMutation = useCreateHolidayApiV1AppHolidaysPost({
    mutation: {
      onSuccess: async () => {
        setHolidayDate("");
        setName("");
        setErrorMsg(null);
        await invalidate();
      },
      onError: (err) => setErrorMsg(extractErrorMessage(err, "Erro ao adicionar feriado.")),
    },
  });

  const deleteMutation = useDeleteHolidayApiV1AppHolidaysHolidayIdDelete({
    mutation: { onSuccess: invalidate },
  });

  function handleAdd(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!holidayDate || !name.trim()) return;
    createMutation.mutate({
      data: {
        holiday_date: holidayDate,
        name: name.trim(),
        is_closed: true,
      },
    });
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <CalendarOff className="size-4" />
          Feriados & Folgas
        </CardTitle>
        <CardDescription>Datas em que o estabelecimento permanecerá fechado.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {isOwner && (
          <form onSubmit={handleAdd} className="flex flex-col gap-2 sm:flex-row">
            <Input
              type="date"
              value={holidayDate}
              onChange={(e) => setHolidayDate(e.target.value)}
              className="sm:w-36"
              required
            />
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Nome do feriado"
              required
            />
            <Button type="submit" disabled={createMutation.isPending}>
              <Plus className="size-4" />
              Adicionar
            </Button>
          </form>
        )}

        {errorMsg && <p className="text-xs text-destructive">{errorMsg}</p>}

        {holidays.length === 0 ? (
          <p className="text-xs text-muted-foreground">Nenhum feriado cadastrado.</p>
        ) : (
          <div className="divide-y">
            {holidays.map((h) => (
              <div
                key={h.id}
                className="flex items-center justify-between py-2 text-xs first:pt-0 last:pb-0"
              >
                <div>
                  <span className="font-medium">{h.name}</span>
                  <span className="ml-2 text-muted-foreground">{h.holiday_date}</span>
                </div>
                {isOwner && (
                  <Button
                    size="icon-xs"
                    variant="ghost"
                    aria-label="Remover feriado"
                    onClick={() => deleteMutation.mutate({ holidayId: h.id })}
                  >
                    <Trash2 className="size-3.5 text-muted-foreground" />
                  </Button>
                )}
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
