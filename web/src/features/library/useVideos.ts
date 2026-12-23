import { useMemo } from "react";
import { useSearchParams } from "react-router";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { get } from "@/lib/api";
import type { VideoItem } from "@/lib/types";

export type LibFilters = {
  q: string;
  status: string;
  project: string;
  folder: string;
  mode: string;
  rating: number;
  fav: boolean;
  sort: string;
  group: string;
};

export function useLibFilters(): [LibFilters, (p: Partial<LibFilters>) => void] {
  const [sp, setSp] = useSearchParams();
  const f: LibFilters = {
    q: sp.get("q") ?? "",
    status: sp.get("status") ?? "",
    project: sp.get("project") ?? "",
    folder: sp.get("folder") ?? "",
    mode: sp.get("mode") ?? "",
    rating: Number(sp.get("rating") ?? 0),
    fav: sp.get("fav") === "1",
    sort: sp.get("sort") ?? "newest",
    group: sp.get("group") ?? "day",
  };
  const set = (p: Partial<LibFilters>) => {
    const next = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(p)) {
      if (v === "" || v === 0 || v === false || v == null || (k === "sort" && v === "newest") || (k === "group" && v === "day")) next.delete(k);
      else next.set(k, typeof v === "boolean" ? (v ? "1" : "0") : String(v));
    }
    setSp(next, { replace: true });
  };
  return [f, set];
}

export function videosQueryString(f: LibFilters) {
  const p = new URLSearchParams();
  if (f.q) p.set("q", f.q);
  if (f.status === "favorite") p.set("favorite", "true");
  else if (f.status) p.set("status", f.status);
  if (f.project === "__none") p.set("unassigned", "true");
  else if (f.project) p.set("project_id", f.project);
  if (f.folder) p.set("folder", f.folder);
  if (f.mode) p.set("mode", f.mode);
  if (f.rating) p.set("rating", String(f.rating));
  if (f.fav) p.set("favorite", "true");
  p.set("sort", f.sort);
  p.set("limit", "1000");
  return p.toString();
}

export function useVideos(f: LibFilters) {
  const qs = useMemo(() => videosQueryString(f), [f.q, f.status, f.project, f.folder, f.mode, f.rating, f.fav, f.sort]); // eslint-disable-line react-hooks/exhaustive-deps
  return useQuery({
    queryKey: ["videos", qs],
    queryFn: () => get<{ items: VideoItem[]; total: number }>(`/api/videos?${qs}`),
    placeholderData: keepPreviousData,
    staleTime: 5_000,
  });
}

export type Facets = {
  folders: { folder: string; n: number }[];
  projects: { id: string; name: string; n: number }[];
  counts: { total: number; pending: number; adopted: number; rejected: number; favorite: number };
};

export function useFacets() {
  return useQuery({ queryKey: ["videos", "facets"], queryFn: () => get<Facets>("/api/videos/facets"), staleTime: 10_000 });
}
