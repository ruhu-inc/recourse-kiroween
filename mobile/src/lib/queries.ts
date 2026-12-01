// Server data the screens share, through TanStack Query (memory only; see
// session.tsx). Keys name the resource, never its content.
import { useQuery } from "@tanstack/react-query";
import { api } from "@recourse/core/api";
import { documentsSettling } from "@recourse/core/documentPolling";

export const keys = {
  matters: ["matters"] as const,
  coverage: ["coverage"] as const,
  myAgent: ["my-agent"] as const,
  summary: (id: string) => ["matter", id, "summary"] as const,
  timeline: (id: string) => ["matter", id, "timeline"] as const,
  documents: (id: string) => ["matter", id, "documents"] as const,
  documentText: (matterId: string, documentId: string) => ["matter", matterId, "document", documentId, "text"] as const,
  documentFacts: (matterId: string, documentId: string) => ["matter", matterId, "document", documentId, "facts"] as const,
  lawyerMatches: (matterId: string | null, q: string) => ["lawyer-matches", matterId ?? "none", q] as const,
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

export function useMatterDocuments(id: string) {
  return useQuery({
    queryKey: keys.documents(id),
    queryFn: async () => (await api.listDocuments(id)).documents,
    refetchInterval: (query) => {
      const docs = query.state.data;
      return docs && documentsSettling(docs) ? 3000 : false;
    },
  });
}

export function useDocumentText(matterId: string, documentId: string) {
  return useQuery({
    queryKey: keys.documentText(matterId, documentId),
    queryFn: () => api.documentText(matterId, documentId),
  });
}

export function useDocumentFacts(matterId: string, documentId: string) {
  return useQuery({
    queryKey: keys.documentFacts(matterId, documentId),
    queryFn: async () => (await api.documentFacts(matterId, documentId)).facts,
  });
}

export function useLawyerMatches(matterId: string | null, query: string) {
  return useQuery({
    queryKey: keys.lawyerMatches(matterId, query),
    queryFn: () => api.lawyerMatches(matterId, query),
  });
}
