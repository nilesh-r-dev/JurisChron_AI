import { api as ownerApi } from "../services/api";
import { useWorkspaceAccount } from "../components/AuthGate";

export function useMemberWorkspace() {
  return useWorkspaceAccount()?.role === "member";
}

// Explicit namespace: member requests can never fall back to owner endpoints.
export function memberApi(path, method = "GET", data) {
  if (typeof path !== "string" || !path.startsWith("/") || path.startsWith("//") || path.includes("..")) {
    return Promise.reject(new Error("Invalid private workspace request."));
  }
  return ownerApi("/member/ui" + path, method, data);
}

export function memberRecordApi(path, method = "GET", data) {
  const value=path.startsWith("/document-pages/")?path+(path.includes("?")?"&":"?")+"record_index=1":path;
  return memberApi(value,method,data);
}

export function useWorkspaceApi(legacyRecords = false) {
  return useMemberWorkspace() ? (legacyRecords ? memberRecordApi : memberApi) : ownerApi;
}
