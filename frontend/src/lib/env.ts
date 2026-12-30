// Where the core is and whether we run inside the Tauri shell (or a plain browser with `npm run dev`).
export const CORE_URL = (import.meta.env.VITE_CORE_URL as string | undefined) ?? "ws://127.0.0.1:8765/ws";
export const HTTP_BASE = CORE_URL.replace(/^ws/, "http").replace(/\/ws\/?$/, "");
export const IN_TAURI = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
