/**
 * Resolve backend connection info.
 * In Tauri: ask the Rust supervisor via get_backend_info.
 * In web-dev: use VITE_API_URL + VITE_API_TOKEN.
 */

import { setBackendInfo, type BackendInfo } from "./api";

declare global {
  interface Window {
    __TAURI__?: unknown;
    __TAURI_INTERNALS__?: unknown;
  }
}

function isTauri(): boolean {
  return (
    typeof window !== "undefined" &&
    ("__TAURI_INTERNALS__" in window || "__TAURI__" in window)
  );
}

export async function initBackend(): Promise<BackendInfo> {
  if (isTauri()) {
    try {
      // Dynamic import so the web build does not hard-require Tauri
      const { invoke } = await import("@tauri-apps/api/core");
      const info = await invoke<BackendInfo>("get_backend_info");
      setBackendInfo(info);
      return info;
    } catch (err) {
      console.error("Failed to get backend info from Tauri", err);
      throw err;
    }
  }

  const baseUrl = import.meta.env.VITE_API_URL as string | undefined;
  const token = import.meta.env.VITE_API_TOKEN as string | undefined;
  if (!baseUrl || !token) {
    throw new Error(
      "Set VITE_API_URL and VITE_API_TOKEN for web development, or run inside Tauri.",
    );
  }
  const info = { baseUrl, token };
  setBackendInfo(info);
  return info;
}
