import { create } from "zustand";
import type { NavPage } from "../lib/types";

interface StudioState {
  page: NavPage;
  theme: "dark" | "light";
  selectedProjectId: string | null;
  selectedJobId: string | null;
  selectedReelIndex: number;
  setPage: (page: NavPage) => void;
  toggleTheme: () => void;
  selectProject: (id: string | null) => void;
  selectJob: (id: string | null, reelIdx?: number) => void;
  selectReel: (idx: number) => void;
}

export const useStudioStore = create<StudioState>((set) => ({
  page: "dashboard",
  theme: "dark",
  selectedProjectId: null,
  selectedJobId: null,
  selectedReelIndex: 1,
  setPage: (page) => set({ page }),
  toggleTheme: () =>
    set((s) => {
      const next = s.theme === "dark" ? "light" : "dark";
      document.documentElement.classList.toggle("light", next === "light");
      document.documentElement.classList.toggle("dark", next === "dark");
      return { theme: next };
    }),
  selectProject: (selectedProjectId) => set({ selectedProjectId }),
  selectJob: (selectedJobId, reelIdx = 1) =>
    set({ selectedJobId, selectedReelIndex: reelIdx }),
  selectReel: (selectedReelIndex) => set({ selectedReelIndex }),
}));
