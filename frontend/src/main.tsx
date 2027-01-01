import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ChatWindow } from "./Chat";
import { Setup } from "./Setup";
import "./index.css";

// Stage E: her windows load this page. "main" is her; "chat" is the chat, in its own window (S3); "setup" is the first
// start on another PC (tools/installer), alone.
type Meta = { metadata?: { currentWindow?: { label?: string } } };
const label = (window as unknown as { __TAURI_INTERNALS__?: Meta }).__TAURI_INTERNALS__?.metadata?.currentWindow?.label;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {label === "setup" ? <Setup /> : label === "chat" ? <ChatWindow /> : <App />}
  </StrictMode>,
);
