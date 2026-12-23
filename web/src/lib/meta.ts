import { useQuery } from "@tanstack/react-query";
import { get } from "./api";

export type Meta = {
  boot_id: string;
  version: string;
  demo: boolean;
  local: boolean;
  port: number;
  hostname: string;
  lan_urls: string[];
  lan_enabled: boolean;
  code_set: boolean;
  paths: { data?: string; comfy_main?: string };
};

export function useMeta() {
  return useQuery({ queryKey: ["meta"], queryFn: () => get<Meta>("/api/meta"), staleTime: 60_000 });
}

export type AuthState = { local: boolean; authed: boolean; lan_enabled: boolean; code_set: boolean };
