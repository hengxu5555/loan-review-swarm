import { create } from "zustand";
import type { Evidence } from "./api";
type WorkspaceState = {
  selectionVersion: number;
  documentId: string | null;
  selectDocument: (id: string) => void;
  evidence: Evidence | null;
  selectEvidence: (evidence: Evidence | null) => void;
  filter: string;
  setFilter: (value: string) => void;
};
export const useWorkspace = create<WorkspaceState>((set) => ({
  selectionVersion: 0,
  documentId: null,
  selectDocument: (documentId) =>
    set((state) => ({
      documentId,
      evidence: null,
      selectionVersion: state.selectionVersion + 1,
    })),
  evidence: null,
  selectEvidence: (evidence) =>
    set((state) => ({
      evidence,
      documentId: null,
      selectionVersion: state.selectionVersion + 1,
    })),
  filter: "all",
  setFilter: (filter) => set({ filter }),
}));
