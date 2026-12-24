import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { App } from "./App";
import { applyDensity, applyMotion, applyTheme, read, type Theme } from "./lib/prefs";
import "./styles/index.css";

applyTheme((read("theme") as Theme) ?? "system");
applyDensity(read("density") === "compact");
applyMotion(read("motion") === "reduce");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={new QueryClient()}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
