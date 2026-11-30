import { useState, type FormEvent } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { Bot, Headphones, Loader2, Send } from "lucide-react";
import {
  getListHandoffMessagesApiV1AppHandoffsConversationIdMessagesGetQueryKey,
  getListHandoffsApiV1AppHandoffsGetQueryKey,
  useListHandoffMessagesApiV1AppHandoffsConversationIdMessagesGet,
  useListHandoffsApiV1AppHandoffsGet,
  useResumeBotForCustomerApiV1AppHandoffsCustomerPhoneResumePost,
  useSendHumanMessageApiV1AppHandoffsCustomerPhoneMessagesPost,
} from "@/api/generated/app-handoffs/app-handoffs";
import type { HandoffConversationResponse } from "@/api/generated/endpoints.schemas";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerHeader,
  DrawerTitle,
} from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { extractErrorMessage, formatDateTimeShort } from "@/lib/format";

export const Route = createFileRoute("/_app/app/handoffs")({
  component: HandoffsPage,
});

function HandoffsPage() {
  const queryClient = useQueryClient();
  const [includeAll, setIncludeAll] = useState(false);
  const [activeConversation, setActiveConversation] =
    useState<HandoffConversationResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: handoffs = [], isLoading } = useListHandoffsApiV1AppHandoffsGet(
    { include_all: includeAll },
    { query: { refetchInterval: 15_000 } },
  );

  const invalidateHandoffs = async () => {
    await queryClient.invalidateQueries({
      queryKey: getListHandoffsApiV1AppHandoffsGetQueryKey(),
    });
  };

  const resumeMutation =
    useResumeBotForCustomerApiV1AppHandoffsCustomerPhoneResumePost({
      mutation: {
        onSuccess: async () => {
          setErrorMsg(null);
          await invalidateHandoffs();
          setActiveConversation(null);
        },
        onError: (err) => {
          setErrorMsg(extractErrorMessage(err, "Erro ao devolver conversa para o bot."));
        },
      },
    });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold leading-tight">Atendimento Humano</h1>
          <p className="text-xs text-muted-foreground">
            Clientes com bot pausado aguardando resposta da equipe.
          </p>
        </div>

        <div className="flex gap-1">
          <Button
            size="xs"
            variant={!includeAll ? "default" : "outline"}
            onClick={() => setIncludeAll(false)}
          >
            Pausados
          </Button>
          <Button
            size="xs"
            variant={includeAll ? "default" : "outline"}
            onClick={() => setIncludeAll(true)}
          >
            Todos
          </Button>
        </div>
      </div>

      {errorMsg && (
        <p className="rounded-lg bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {errorMsg}
        </p>
      )}

      {isLoading ? (
        <div className="flex items-center justify-center py-12 text-sm text-muted-foreground">
          <Loader2 className="mr-2 size-4 animate-spin" />
          Carregando atendimentos...
        </div>
      ) : handoffs.length === 0 ? (
        <Card>
          <CardContent className="space-y-2 py-10 text-center">
            <Headphones className="mx-auto size-8 text-muted-foreground/60" />
            <p className="text-sm font-medium">Nenhuma conversa aguardando humano</p>
            <p className="text-xs text-muted-foreground">
              O chatbot está respondendo todos os clientes automaticamente.
            </p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-2.5">
          {handoffs.map((conv) => (
            <Card key={conv.id}>
              <CardContent className="space-y-3 py-3.5">
                <button
                  type="button"
                  onClick={() => setActiveConversation(conv)}
                  className="w-full space-y-1 text-left"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">
                      {conv.customer_name || conv.customer_phone}
                    </span>
                    <Badge
                      variant={conv.status === "handoff" ? "destructive" : "secondary"}
                    >
                      {conv.status === "handoff" ? "Bot pausado" : "Bot ativo"}
                    </Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {conv.customer_phone} • {formatDateTimeShort(conv.last_message_at)}
                  </p>
                  {conv.last_message_preview && (
                    <p className="line-clamp-2 rounded-lg bg-muted/60 px-2.5 py-1.5 text-xs">
                      {conv.last_message_preview}
                    </p>
                  )}
                </button>

                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    className="flex-1"
                    onClick={() => setActiveConversation(conv)}
                  >
                    Abrir conversa
                  </Button>
                  {conv.status === "handoff" && (
                    <Button
                      size="sm"
                      className="flex-1"
                      disabled={resumeMutation.isPending}
                      onClick={() =>
                        resumeMutation.mutate({ customerPhone: conv.customer_phone })
                      }
                    >
                      <Bot className="size-3.5" />
                      Devolver ao bot
                    </Button>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <ConversationDrawer
        conversation={activeConversation}
        onClose={() => setActiveConversation(null)}
        onResumed={invalidateHandoffs}
      />
    </div>
  );
}

function ConversationDrawer({
  conversation,
  onClose,
  onResumed,
}: {
  conversation: HandoffConversationResponse | null;
  onClose: () => void;
  onResumed: () => Promise<void>;
}) {
  const queryClient = useQueryClient();
  const [replyText, setReplyText] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const convId = conversation?.id ?? "";
  const { data: messages = [], isLoading } =
    useListHandoffMessagesApiV1AppHandoffsConversationIdMessagesGet(
      convId,
      { limit: 50 },
      { query: { enabled: Boolean(convId) } },
    );

  const sendMutation = useSendHumanMessageApiV1AppHandoffsCustomerPhoneMessagesPost({
    mutation: {
      onSuccess: async () => {
        setReplyText("");
        setErrorMsg(null);
        if (convId) {
          await queryClient.invalidateQueries({
            queryKey:
              getListHandoffMessagesApiV1AppHandoffsConversationIdMessagesGetQueryKey(
                convId,
                { limit: 50 },
              ),
          });
        }
        await onResumed();
      },
      onError: (err) => setErrorMsg(extractErrorMessage(err, "Erro ao enviar mensagem.")),
    },
  });

  const resumeMutation =
    useResumeBotForCustomerApiV1AppHandoffsCustomerPhoneResumePost({
      mutation: {
        onSuccess: async () => {
          setErrorMsg(null);
          await onResumed();
          onClose();
        },
        onError: (err) =>
          setErrorMsg(extractErrorMessage(err, "Erro ao devolver conversa ao bot.")),
      },
    });

  function handleSend(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!conversation || !replyText.trim()) return;
    sendMutation.mutate({
      customerPhone: conversation.customer_phone,
      data: { text: replyText.trim(), channel: "whatsapp" },
    });
  }

  return (
    <Drawer
      open={conversation !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      showSwipeHandle
    >
      <DrawerContent className="h-[80dvh]">
        <DrawerHeader>
          <div className="flex items-center justify-between gap-2">
            <div>
              <DrawerTitle>
                {conversation?.customer_name || conversation?.customer_phone}
              </DrawerTitle>
              <DrawerDescription>{conversation?.customer_phone}</DrawerDescription>
            </div>
            {conversation?.status === "handoff" && (
              <Button
                size="sm"
                variant="secondary"
                disabled={resumeMutation.isPending}
                onClick={() =>
                  resumeMutation.mutate({
                    customerPhone: conversation.customer_phone,
                  })
                }
              >
                <Bot className="size-3.5" />
                Devolver ao bot
              </Button>
            )}
          </div>
        </DrawerHeader>

        <div className="flex-1 space-y-2 overflow-y-auto px-4 py-3">
          {isLoading ? (
            <p className="py-6 text-center text-xs text-muted-foreground">
              Carregando histórico...
            </p>
          ) : messages.length === 0 ? (
            <p className="py-6 text-center text-xs text-muted-foreground">
              Sem mensagens registradas ainda.
            </p>
          ) : (
            messages.map((msg) => {
              const isInbound = msg.direction === "inbound";
              return (
                <div
                  key={msg.id}
                  className={`flex flex-col ${isInbound ? "items-start" : "items-end"}`}
                >
                  <div
                    className={`max-w-[85%] rounded-2xl px-3 py-2 text-xs ${
                      isInbound
                        ? "bg-muted text-foreground"
                        : msg.sender_type === "human"
                          ? "bg-primary text-primary-foreground"
                          : "bg-secondary text-secondary-foreground"
                    }`}
                  >
                    <p className="whitespace-pre-wrap">{msg.content || `[${msg.kind}]`}</p>
                  </div>
                  <span className="mt-0.5 px-1 text-[10px] text-muted-foreground">
                    {msg.sender_type === "customer"
                      ? "Cliente"
                      : msg.sender_type === "human"
                        ? "Equipe"
                        : "Bot"}{" "}
                    • {formatDateTimeShort(msg.created_at)}
                  </span>
                </div>
              );
            })
          )}
        </div>

        <form onSubmit={handleSend} className="space-y-2 border-t p-3">
          {errorMsg && (
            <p className="rounded-lg bg-destructive/10 px-2.5 py-1.5 text-xs text-destructive">
              {errorMsg}
            </p>
          )}
          <div className="flex gap-2">
            <Input
              value={replyText}
              onChange={(e) => setReplyText(e.target.value)}
              placeholder="Responder pelo WhatsApp..."
            />
            <Button type="submit" size="icon" disabled={sendMutation.isPending}>
              {sendMutation.isPending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Send className="size-4" />
              )}
            </Button>
          </div>
        </form>
      </DrawerContent>
    </Drawer>
  );
}
