import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";

const safeStorage = createJSONStorage(() => {
  try {
    const k = "__h3wb_probe";
    localStorage.setItem(k, "1");
    localStorage.removeItem(k);
    return localStorage;
  } catch {
    const mem = new Map<string, string>();
    return {
      getItem: (k: string) => mem.get(k) ?? null,
      setItem: (k: string, v: string) => void mem.set(k, v),
      removeItem: (k: string) => void mem.delete(k),
    };
  }
});

type UiState = {
  sidebarCollapsed: boolean;
  cardSize: number;
  libraryGroup: "none" | "day" | "project" | "folder";
  librarySort: "newest" | "oldest" | "rating" | "duration" | "size" | "run";
  monitorWindow: number;
  reviewPanel: boolean;
  toggleSidebar: () => void;
  set: (p: Partial<UiState>) => void;
};

export const useUi = create<UiState>()(
  persist(
    (set) => ({
      sidebarCollapsed: false,
      cardSize: 280,
      libraryGroup: "day",
      librarySort: "newest",
      monitorWindow: 5,
      reviewPanel: true,
      toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
      set: (p) => set(p),
    }),
    { name: "h3wb-ui", storage: safeStorage, version: 1 },
  ),
);

export { safeStorage };
