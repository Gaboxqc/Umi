// Two windows in the app (Stage E1): her window ("main": she stands on the desktop) and the chat window
// ("chat", hidden until you click her). In a browser (`npm run dev`) both show side by side on one page.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { Chat } from "./Chat";
import { Desk } from "./Desk";
import { LocalBus, TauriBus } from "./lib/bus";
import { IN_TAURI } from "./lib/env";
import "./index.css";

const bus = IN_TAURI ? new TauriBus() : new LocalBus();

function Root() {
  if (!IN_TAURI) {
    return (
      <div className="flex h-full bg-slate-950">
        <aside className="w-2/5 min-w-[240px] max-w-[520px] border-r border-slate-800">
          <Desk bus={bus} desktop={false} />
        </aside>
        <Chat bus={bus} window={false} />
      </div>
    );
  }
  if (getCurrentWindow().label === "chat") {
    document.documentElement.classList.add("chat");
    return <Chat bus={bus} window />;
  }
  return <Desk bus={bus} desktop />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
