import {
  Link,
  Outlet,
  createFileRoute,
  redirect,
  useNavigate,
} from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import {
  CalendarDays,
  Headphones,
  LogOut,
  Scissors,
  Settings,
} from "lucide-react";
import {
  getGetMeApiV1AuthMeGetQueryKey,
  useLogoutApiV1AuthLogoutPost,
} from "@/api/generated/auth/auth";
import { useListHandoffsApiV1AppHandoffsGet } from "@/api/generated/app-handoffs/app-handoffs";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ensureCurrentUser } from "@/lib/auth";

export const Route = createFileRoute("/_app")({
  beforeLoad: async ({ context }) => {
    const user = await ensureCurrentUser(context.queryClient);
    if (!user) {
      throw redirect({ to: "/login" });
    }
    if (user.role === "super_admin" || !user.tenant_id) {
      throw redirect({ to: "/admin" });
    }
    return { user };
  },
  component: AppLayout,
});

function AppLayout() {
  const { user } = Route.useRouteContext();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const { data: handoffs } = useListHandoffsApiV1AppHandoffsGet(undefined, {
    query: { refetchInterval: 30_000 },
  });
  const pendingHandoffs = handoffs?.length ?? 0;

  const logoutMutation = useLogoutApiV1AuthLogoutPost({
    mutation: {
      onSettled: async () => {
        queryClient.removeQueries({ queryKey: getGetMeApiV1AuthMeGetQueryKey() });
        queryClient.clear();
        await navigate({ to: "/login" });
      },
    },
  });

  return (
    <div className="flex min-h-dvh flex-col bg-muted/20">
      <header className="sticky top-0 z-30 border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80">
        <div className="mx-auto flex h-14 max-w-2xl items-center justify-between px-4">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold leading-tight">
              {user.tenant_name ?? "Meu Estabelecimento"}
            </p>
            <div className="flex items-center gap-1.5">
              <span className="truncate text-xs text-muted-foreground">{user.full_name}</span>
              <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
                {user.role === "owner" ? "Dono" : "Equipe"}
              </Badge>
            </div>
          </div>

          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Sair"
            onClick={() => logoutMutation.mutate()}
            disabled={logoutMutation.isPending}
          >
            <LogOut className="size-4" />
          </Button>
        </div>
      </header>

      <main className="mx-auto w-full max-w-2xl flex-1 px-4 pt-4 pb-24">
        <Outlet />
      </main>

      <nav
        aria-label="Navegação principal"
        className="fixed inset-x-0 bottom-0 z-30 border-t bg-background/95 pb-[env(safe-area-inset-bottom)] backdrop-blur supports-[backdrop-filter]:bg-background/85"
      >
        <div className="mx-auto grid h-16 max-w-2xl grid-cols-4">
          <Link
            to="/app/agenda"
            className="flex flex-col items-center justify-center gap-1 text-[11px] font-medium text-muted-foreground transition-colors [&.active]:text-primary"
          >
            <CalendarDays className="size-5" />
            <span>Agenda</span>
          </Link>
          <Link
            to="/app/catalogo"
            className="flex flex-col items-center justify-center gap-1 text-[11px] font-medium text-muted-foreground transition-colors [&.active]:text-primary"
          >
            <Scissors className="size-5" />
            <span>Serviços</span>
          </Link>
          <Link
            to="/app/handoffs"
            className="relative flex flex-col items-center justify-center gap-1 text-[11px] font-medium text-muted-foreground transition-colors [&.active]:text-primary"
          >
            <div className="relative">
              <Headphones className="size-5" />
              {pendingHandoffs > 0 && (
                <span className="absolute -top-1.5 -right-2.5 flex min-w-4 items-center justify-center rounded-full bg-destructive px-1 text-[10px] font-semibold text-white">
                  {pendingHandoffs}
                </span>
              )}
            </div>
            <span>Atendimento</span>
          </Link>
          <Link
            to="/app/ajustes"
            className="flex flex-col items-center justify-center gap-1 text-[11px] font-medium text-muted-foreground transition-colors [&.active]:text-primary"
          >
            <Settings className="size-5" />
            <span>Ajustes</span>
          </Link>
        </div>
      </nav>
    </div>
  );
}
