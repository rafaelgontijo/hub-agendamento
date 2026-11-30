import type { QueryClient } from "@tanstack/react-query";
import {
  getGetMeApiV1AuthMeGetQueryKey,
  getGetMeApiV1AuthMeGetQueryOptions,
} from "@/api/generated/auth/auth";
import type { AuthUserResponse } from "@/api/generated/endpoints.schemas";

export async function ensureCurrentUser(
  queryClient: QueryClient,
): Promise<AuthUserResponse | null> {
  try {
    return await queryClient.ensureQueryData(
      getGetMeApiV1AuthMeGetQueryOptions({
        query: {
          retry: false,
          staleTime: 60_000,
        },
      }),
    );
  } catch {
    queryClient.setQueryData(getGetMeApiV1AuthMeGetQueryKey(), null);
    return null;
  }
}

export function homeRouteForRole(role: string): "/admin" | "/app/agenda" {
  return role === "super_admin" ? "/admin" : "/app/agenda";
}
