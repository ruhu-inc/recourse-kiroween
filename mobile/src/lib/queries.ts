// Server data the screens share, through TanStack Query (memory only; see
// session.tsx). Keys name the resource, never its content.
import { useQuery } from "@tanstack/react-query";
import { api } from "@recourse/core/api";

export const keys = {
  matters: ["matters"] as const,
  coverage: ["coverage"] as const,
  myAgent: ["my-agent"] as const,
  summary: (id: string) => ["matter", id, "summary"] as const,
  timeline: (id: string) => ["matter", id, "timeline"] as const,
  notifications: ["notifications"] as const,
  memories: ["memories"] as const,
  account: ["account"] as const,
};

/** The account: role, and the person's own private handle (D54). */
export function useAccount() {
  return useQuery({ queryKey: keys.account, queryFn: () => api.account() });
}

export function useMatters() {
  return useQuery({ queryKey: keys.matters, queryFn: async () => (await api.listMatters()).matters });
}

export function useCoverage() {
  return useQuery({ queryKey: keys.coverage, queryFn: () => api.coverage(), staleTime: 10 * 60_000 });
}

/** The person's agent's name, as the web app shows it ("Your agent" until known). */
export function useAgentName(): string {
  const { data } = useQuery({ queryKey: keys.myAgent, queryFn: () => api.myAgent(), staleTime: 10 * 60_000 });
  return data?.display_name?.trim() || "Your agent";
}

export function useSummary(id: string) {
  return useQuery({ queryKey: keys.summary(id), queryFn: () => api.summary(id) });
}

export function useTimeline(id: string) {
  return useQuery({ queryKey: keys.timeline(id), queryFn: async () => (await api.timeline(id)).turns });
}
