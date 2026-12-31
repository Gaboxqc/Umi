import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ChatWindow } from "./Chat";
import "./index.css";

// Stage E: two windows load this page. "main" is her; "chat" is the chat, in its own window (S3).
type Meta = { metadata?: { currentWindow?: { label?: string } } };
const label = (window as unknown as { __TAURI_INTERNALS__?: Meta }).__TAURI_INTERNALS__?.metadata?.currentWindow?.label;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {label === "chat" ? <ChatWindow /> : <App />}
  </StrictMode>,
);
