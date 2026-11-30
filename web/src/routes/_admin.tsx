import {
  Link,
  Outlet,
  createFileRoute,
  redirect,
  useNavigate,
} from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { Building2, LayoutDashboard, LogOut, ShieldCheck } from "lucide-react";
import {
  getGetMeApiV1AuthMeGetQueryKey,
  useLogoutApiV1AuthLogoutPost,
} from "@/api/generated/auth/auth";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ensureCurrentUser } from "@/lib/auth";

export const Route = createFileRoute("/_admin")({
  beforeLoad: async ({ context }) => {
    const user = await ensureCurrentUser(context.queryClient);
    if (!user) {
      throw redirect({ to: "/login" });
    }
    if (user.role !== "super_admin") {
      throw redirect({ to: "/app/agenda" });
    }
    return { user };
  },
  component: AdminLayout,
});

function AdminLayout() {
  const { user } = Route.useRouteContext();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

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
    <div className="flex min-h-dvh flex-col bg-muted/20 md:flex-row">
      <aside className="flex shrink-0 flex-col border-b bg-background md:w-64 md:border-r md:border-b-0">
        <div className="flex items-center justify-between border-b px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <ShieldCheck className="size-4" />
            </div>
            <div>
              <p className="text-sm font-semibold leading-none">Hub Backoffice</p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">SaaS Super Admin</p>
            </div>
          </div>
          <Badge variant="secondary" className="md:hidden">
            Admin
          </Badge>
        </div>

        <nav className="flex gap-1 overflow-x-auto p-2 md:flex-1 md:flex-col md:p-3">
          <Link
            to="/admin"
            activeOptions={{ exact: true }}
            className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground [&.active]:bg-primary/10 [&.active]:text-primary"
          >
            <LayoutDashboard className="size-4" />
            Visão Geral
          </Link>
          <Link
            to="/admin/tenants"
            className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground [&.active]:bg-primary/10 [&.active]:text-primary"
          >
            <Building2 className="size-4" />
            Estabelecimentos
          </Link>
        </nav>

        <div className="hidden border-t p-3 md:block">
          <div className="mb-2.5 px-2">
            <p className="truncate text-sm font-medium">{user.full_name}</p>
            <p className="truncate text-xs text-muted-foreground">{user.email}</p>
          </div>
          <Button
            variant="outline"
            size="sm"
            className="w-full justify-start"
            onClick={() => logoutMutation.mutate()}
            disabled={logoutMutation.isPending}
          >
            <LogOut className="size-4" />
            Sair
          </Button>
        </div>
      </aside>

      <main className="flex-1 p-4 md:p-8">
        <div className="mx-auto max-w-6xl">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
