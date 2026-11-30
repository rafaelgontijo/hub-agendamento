import { useState, type FormEvent } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import {
  HelpCircle,
  Loader2,
  Plus,
  Power,
  Scissors,
  Trash2,
  Users,
} from "lucide-react";
import {
  getListFaqsApiV1AppFaqsGetQueryKey,
  getListProfessionalsApiV1AppProfessionalsGetQueryKey,
  getListServicesApiV1AppServicesGetQueryKey,
  useCreateFaqApiV1AppFaqsPost,
  useCreateProfessionalApiV1AppProfessionalsPost,
  useCreateServiceApiV1AppServicesPost,
  useDeleteFaqApiV1AppFaqsFaqIdDelete,
  useListFaqsApiV1AppFaqsGet,
  useListProfessionalsApiV1AppProfessionalsGet,
  useListServicesApiV1AppServicesGet,
  useUpdateProfessionalApiV1AppProfessionalsProfessionalIdPatch,
  useUpdateServiceApiV1AppServicesServiceIdPatch,
} from "@/api/generated/app-catalog/app-catalog";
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
import { extractErrorMessage, formatCents, parseBrlToCents } from "@/lib/format";

export const Route = createFileRoute("/_app/app/catalogo")({
  component: CatalogoPage,
});

type CatalogTab = "services" | "professionals" | "faqs";

function CatalogoPage() {
  const { user } = Route.useRouteContext();
  const isOwner = user.role === "owner";
  const [activeTab, setActiveTab] = useState<CatalogTab>("services");

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-3 gap-1.5 rounded-xl bg-muted p-1">
        {(
          [
            ["services", "Serviços", Scissors],
            ["professionals", "Equipe", Users],
            ["faqs", "FAQ Bot", HelpCircle],
          ] as const
        ).map(([tab, label, Icon]) => (
          <button
            key={tab}
            type="button"
            onClick={() => setActiveTab(tab)}
            className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-medium transition-colors ${
              activeTab === tab
                ? "bg-background text-foreground shadow-xs"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <Icon className="size-3.5" />
            {label}
          </button>
        ))}
      </div>

      {!isOwner && (
        <p className="rounded-lg bg-muted px-3 py-2 text-xs text-muted-foreground">
          Modo visualização: apenas o proprietário pode adicionar ou editar itens do catálogo.
        </p>
      )}

      {activeTab === "services" && <ServicesTab isOwner={isOwner} />}
      {activeTab === "professionals" && <ProfessionalsTab isOwner={isOwner} />}
      {activeTab === "faqs" && <FaqsTab isOwner={isOwner} />}
    </div>
  );
}

function ServicesTab({ isOwner }: { isOwner: boolean }) {
  const queryClient = useQueryClient();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [name, setName] = useState("");
  const [priceBrl, setPriceBrl] = useState("50,00");
  const [duration, setDuration] = useState("30");
  const [buffer, setBuffer] = useState("5");
  const [description, setDescription] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: services = [], isLoading } = useListServicesApiV1AppServicesGet();

  const invalidate = () =>
    queryClient.invalidateQueries({
      queryKey: getListServicesApiV1AppServicesGetQueryKey(),
    });

  const createMutation = useCreateServiceApiV1AppServicesPost({
    mutation: {
      onSuccess: async () => {
        setName("");
        setDescription("");
        setErrorMsg(null);
        await invalidate();
        setDrawerOpen(false);
      },
      onError: (err) => setErrorMsg(extractErrorMessage(err, "Erro ao criar serviço.")),
    },
  });

  const toggleMutation = useUpdateServiceApiV1AppServicesServiceIdPatch({
    mutation: { onSuccess: invalidate },
  });

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    createMutation.mutate({
      data: {
        name: name.trim(),
        price_cents: parseBrlToCents(priceBrl),
        duration_minutes: Number.parseInt(duration, 10) || 30,
        buffer_minutes: Number.parseInt(buffer, 10) || 0,
        description: description.trim() || null,
      },
    });
  }

  return (
    <div className="space-y-3">
      {isOwner && (
        <Button className="w-full" size="lg" onClick={() => setDrawerOpen(true)}>
          <Plus className="size-4" />
          Novo Serviço
        </Button>
      )}

      {isLoading ? (
        <p className="py-8 text-center text-sm text-muted-foreground">Carregando serviços...</p>
      ) : services.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            Nenhum serviço cadastrado ainda.
          </CardContent>
        </Card>
      ) : (
        services.map((svc) => (
          <Card key={svc.id} className={!svc.is_active ? "opacity-60" : undefined}>
            <CardContent className="flex items-center justify-between gap-3 py-3.5">
              <div className="min-w-0 space-y-0.5">
                <div className="flex items-center gap-2">
                  <span className="font-medium">{svc.name}</span>
                  {!svc.is_active && <Badge variant="secondary">Inativo</Badge>}
                </div>
                <p className="text-xs text-muted-foreground">
                  {formatCents(svc.price_cents)} • {svc.duration_minutes} min
                  {svc.buffer_minutes > 0 ? ` (+${svc.buffer_minutes} min buffer)` : ""}
                </p>
              </div>
              {isOwner && (
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label={svc.is_active ? "Desativar serviço" : "Ativar serviço"}
                  onClick={() =>
                    toggleMutation.mutate({
                      serviceId: svc.id,
                      data: { is_active: !svc.is_active },
                    })
                  }
                >
                  <Power className="size-4" />
                </Button>
              )}
            </CardContent>
          </Card>
        ))
      )}

      <Drawer open={drawerOpen} onOpenChange={setDrawerOpen} showSwipeHandle>
        <DrawerContent>
          <DrawerHeader>
            <DrawerTitle>Novo Serviço</DrawerTitle>
            <DrawerDescription>
              Serviços ativos ficam disponíveis no chatbot e na agenda.
            </DrawerDescription>
          </DrawerHeader>
          <form onSubmit={handleSubmit} className="space-y-3 p-4">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Nome</label>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Corte Degradê"
                required
              />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div className="space-y-1">
                <label className="text-xs font-medium text-muted-foreground">Preço (R$)</label>
                <Input
                  value={priceBrl}
                  onChange={(e) => setPriceBrl(e.target.value)}
                  placeholder="50,00"
                  required
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-muted-foreground">Duração (m)</label>
                <Input
                  type="number"
                  min={5}
                  value={duration}
                  onChange={(e) => setDuration(e.target.value)}
                  required
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-muted-foreground">Buffer (m)</label>
                <Input
                  type="number"
                  min={0}
                  value={buffer}
                  onChange={(e) => setBuffer(e.target.value)}
                />
              </div>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">
                Descrição (opcional)
              </label>
              <Input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Inclui acabamento na navalha"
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
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  "Salvar Serviço"
                )}
              </Button>
            </DrawerFooter>
          </form>
        </DrawerContent>
      </Drawer>
    </div>
  );
}

function ProfessionalsTab({ isOwner }: { isOwner: boolean }) {
  const queryClient = useQueryClient();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [name, setName] = useState("");
  const [bio, setBio] = useState("");
  const [selectedServiceIds, setSelectedServiceIds] = useState<string[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: professionals = [], isLoading } =
    useListProfessionalsApiV1AppProfessionalsGet();
  const { data: services = [] } = useListServicesApiV1AppServicesGet({
    active_only: true,
  });

  const serviceNameMap = new Map(services.map((s) => [s.id, s.name]));

  const invalidate = () =>
    queryClient.invalidateQueries({
      queryKey: getListProfessionalsApiV1AppProfessionalsGetQueryKey(),
    });

  const createMutation = useCreateProfessionalApiV1AppProfessionalsPost({
    mutation: {
      onSuccess: async () => {
        setName("");
        setBio("");
        setSelectedServiceIds([]);
        setErrorMsg(null);
        await invalidate();
        setDrawerOpen(false);
      },
      onError: (err) => setErrorMsg(extractErrorMessage(err, "Erro ao criar profissional.")),
    },
  });

  const toggleMutation =
    useUpdateProfessionalApiV1AppProfessionalsProfessionalIdPatch({
      mutation: { onSuccess: invalidate },
    });

  function toggleSvc(id: string) {
    setSelectedServiceIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  }

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    createMutation.mutate({
      data: {
        name: name.trim(),
        bio: bio.trim() || null,
        service_ids: selectedServiceIds,
      },
    });
  }

  return (
    <div className="space-y-3">
      {isOwner && (
        <Button className="w-full" size="lg" onClick={() => setDrawerOpen(true)}>
          <Plus className="size-4" />
          Novo Profissional
        </Button>
      )}

      {isLoading ? (
        <p className="py-8 text-center text-sm text-muted-foreground">Carregando equipe...</p>
      ) : professionals.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            Nenhum profissional cadastrado ainda.
          </CardContent>
        </Card>
      ) : (
        professionals.map((pro) => (
          <Card key={pro.id} className={!pro.is_active ? "opacity-60" : undefined}>
            <CardContent className="flex items-start justify-between gap-3 py-3.5">
              <div className="min-w-0 space-y-1.5">
                <div className="flex items-center gap-2">
                  <span className="font-medium">{pro.name}</span>
                  {!pro.is_active && <Badge variant="secondary">Inativo</Badge>}
                </div>
                {pro.bio && <p className="text-xs text-muted-foreground">{pro.bio}</p>}
                <div className="flex flex-wrap gap-1">
                  {(pro.service_ids ?? []).map((sid) => (
                    <Badge key={sid} variant="outline" className="font-normal">
                      {serviceNameMap.get(sid) ?? "Serviço"}
                    </Badge>
                  ))}
                </div>
              </div>
              {isOwner && (
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label="Ativar ou desativar profissional"
                  onClick={() =>
                    toggleMutation.mutate({
                      professionalId: pro.id,
                      data: { is_active: !pro.is_active },
                    })
                  }
                >
                  <Power className="size-4" />
                </Button>
              )}
            </CardContent>
          </Card>
        ))
      )}

      <Drawer open={drawerOpen} onOpenChange={setDrawerOpen} showSwipeHandle>
        <DrawerContent>
          <DrawerHeader>
            <DrawerTitle>Novo Profissional</DrawerTitle>
            <DrawerDescription>
              Vincule os serviços que o profissional executa (respeita limite do plano).
            </DrawerDescription>
          </DrawerHeader>
          <form onSubmit={handleSubmit} className="space-y-3 p-4">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Nome</label>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Marcos Barbeiro"
                required
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">
                Bio curta (opcional)
              </label>
              <Input
                value={bio}
                onChange={(e) => setBio(e.target.value)}
                placeholder="Especialista em degradê e barba"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">
                Serviços vinculados
              </label>
              <div className="flex flex-wrap gap-1.5">
                {services.map((svc) => (
                  <Button
                    key={svc.id}
                    type="button"
                    size="xs"
                    variant={selectedServiceIds.includes(svc.id) ? "default" : "outline"}
                    onClick={() => toggleSvc(svc.id)}
                  >
                    {svc.name}
                  </Button>
                ))}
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
                  "Salvar Profissional"
                )}
              </Button>
            </DrawerFooter>
          </form>
        </DrawerContent>
      </Drawer>
    </div>
  );
}

function FaqsTab({ isOwner }: { isOwner: boolean }) {
  const queryClient = useQueryClient();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [category, setCategory] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: faqs = [], isLoading } = useListFaqsApiV1AppFaqsGet();

  const invalidate = () =>
    queryClient.invalidateQueries({
      queryKey: getListFaqsApiV1AppFaqsGetQueryKey(),
    });

  const createMutation = useCreateFaqApiV1AppFaqsPost({
    mutation: {
      onSuccess: async () => {
        setQuestion("");
        setAnswer("");
        setCategory("");
        setErrorMsg(null);
        await invalidate();
        setDrawerOpen(false);
      },
      onError: (err) => setErrorMsg(extractErrorMessage(err, "Erro ao salvar FAQ.")),
    },
  });

  const deleteMutation = useDeleteFaqApiV1AppFaqsFaqIdDelete({
    mutation: { onSuccess: invalidate },
  });

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    createMutation.mutate({
      data: {
        question: question.trim(),
        answer: answer.trim(),
        category: category.trim() || null,
      },
    });
  }

  return (
    <div className="space-y-3">
      {isOwner && (
        <Button className="w-full" size="lg" onClick={() => setDrawerOpen(true)}>
          <Plus className="size-4" />
          Nova Pergunta no FAQ
        </Button>
      )}

      {isLoading ? (
        <p className="py-8 text-center text-sm text-muted-foreground">Carregando FAQ...</p>
      ) : faqs.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            Adicione dúvidas frequentes (ex: formas de pagamento, estacionamento) para o chatbot
            responder automaticamente.
          </CardContent>
        </Card>
      ) : (
        faqs.map((faq) => (
          <Card key={faq.id}>
            <CardContent className="flex items-start justify-between gap-3 py-3.5">
              <div className="min-w-0 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-medium">{faq.question}</p>
                  {faq.category && <Badge variant="secondary">{faq.category}</Badge>}
                </div>
                <p className="text-xs text-muted-foreground">{faq.answer}</p>
              </div>
              {isOwner && (
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label="Excluir FAQ"
                  onClick={() => deleteMutation.mutate({ faqId: faq.id })}
                >
                  <Trash2 className="size-4 text-muted-foreground" />
                </Button>
              )}
            </CardContent>
          </Card>
        ))
      )}

      <Drawer open={drawerOpen} onOpenChange={setDrawerOpen} showSwipeHandle>
        <DrawerContent>
          <DrawerHeader>
            <DrawerTitle>Nova Pergunta Frequente</DrawerTitle>
            <DrawerDescription>
              Injetada diretamente no contexto do agente IA do WhatsApp.
            </DrawerDescription>
          </DrawerHeader>
          <form onSubmit={handleSubmit} className="space-y-3 p-4">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Pergunta</label>
              <Input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Vocês aceitam Pix e cartão?"
                required
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Resposta</label>
              <textarea
                rows={3}
                value={answer}
                onChange={(e) => setAnswer(e.target.value)}
                placeholder="Sim! Aceitamos Pix, débito e crédito sem acréscimo."
                required
                className="w-full rounded-lg border border-input bg-transparent px-2.5 py-2 text-sm outline-none focus-visible:border-ring"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">
                Categoria (opcional)
              </label>
              <Input
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                placeholder="Pagamentos"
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
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  "Salvar no FAQ"
                )}
              </Button>
            </DrawerFooter>
          </form>
        </DrawerContent>
      </Drawer>
    </div>
  );
}
