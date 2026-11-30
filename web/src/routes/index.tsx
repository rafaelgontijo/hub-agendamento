import { createFileRoute, redirect } from "@tanstack/react-router";
import { ensureCurrentUser, homeRouteForRole } from "@/lib/auth";

export const Route = createFileRoute("/")({
  beforeLoad: async ({ context }) => {
    const user = await ensureCurrentUser(context.queryClient);
    if (!user) {
      throw redirect({ to: "/login" });
    }
    throw redirect({ to: homeRouteForRole(user.role) });
  },
  component: () => null,
});
