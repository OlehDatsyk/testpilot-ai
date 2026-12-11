import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { api } from "./api";
import { useWorkspace } from "./auth";
import type { Environment, Meta, Project, Requirement, RunDetail, Suite } from "./types";

export function usePublicConfig() {
  return useQuery({
    queryKey: ["public-config"],
    queryFn: () => api<{ registration_enabled: boolean }>("/api/auth/config", { auth: false }),
    staleTime: Infinity,
  });
}

/** Server capabilities: AI configuration, browsers, step actions and limits. */
export function useMeta() {
  return useQuery({ queryKey: ["meta"], queryFn: () => api<Meta>("/api/meta", { auth: false }), staleTime: 5 * 60_000 });
}

export const isActive = (status: string | undefined) => status === "queued" || status === "running";

/** The project in the URL (/app/projects/:projectId/...). */
export function useProjectId(): string {
  const { projectId } = useParams();
  if (!projectId) throw new Error("No project in the URL");
  return projectId;
}

export function useProject(projectId: string | undefined) {
  const { id, path } = useWorkspace();
  return useQuery({
    queryKey: ["ws", id, "project", projectId],
    queryFn: () => api<Project>(path(`/projects/${projectId}`)),
    enabled: Boolean(projectId),
  });
}

export function useProjects() {
  const { id, path } = useWorkspace();
  return useQuery({ queryKey: ["ws", id, "projects"], queryFn: () => api<Project[]>(path("/projects")) });
}

export function useRequirements(projectId: string) {
  const { id, path } = useWorkspace();
  return useQuery({
    queryKey: ["ws", id, "project", projectId, "requirements"],
    queryFn: () => api<Requirement[]>(path(`/projects/${projectId}/requirements`)),
  });
}

export function useSuites(projectId: string) {
  const { id, path } = useWorkspace();
  return useQuery({
    queryKey: ["ws", id, "project", projectId, "suites"],
    queryFn: () => api<Suite[]>(path(`/projects/${projectId}/suites`)),
  });
}

export function useEnvironments(projectId: string) {
  const { id, path } = useWorkspace();
  return useQuery({
    queryKey: ["ws", id, "project", projectId, "environments"],
    queryFn: () => api<Environment[]>(path(`/projects/${projectId}/environments`)),
  });
}

/** A run, polled every second while it is queued or running. */
export function useRun(runId: string | undefined) {
  const { id, path } = useWorkspace();
  return useQuery({
    queryKey: ["ws", id, "run", runId],
    queryFn: () => api<RunDetail>(path(`/runs/${runId}`)),
    enabled: Boolean(runId),
    refetchInterval: (q) => (isActive(q.state.data?.status) ? 1000 : false),
  });
}

export function useDocumentTitle(title: string) {
  useEffect(() => {
    document.title = title ? `${title} · TestPilot AI` : "TestPilot AI";
  }, [title]);
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return debounced;
}

const LAST_PROJECT = "tp.project";

export function rememberProject(workspaceId: string, projectId: string) {
  try {
    localStorage.setItem(`${LAST_PROJECT}.${workspaceId}`, projectId);
  } catch {
    /* storage unavailable */
  }
}

export function lastProject(workspaceId: string): string | null {
  try {
    return localStorage.getItem(`${LAST_PROJECT}.${workspaceId}`);
  } catch {
    return null;
  }
}
