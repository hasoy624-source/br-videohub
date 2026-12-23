import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router";
import { Toaster } from "sonner";
import "@fontsource-variable/inter";
import "@fontsource-variable/noto-sans-sc";
import "./styles/index.css";
import { queryClient } from "./lib/query";
import { router } from "./app/router";
import { TooltipProvider } from "./components/ui/overlay";
import { rt } from "./lib/ws";
import { wireSys } from "./stores/sys";

rt.start();
wireSys();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <RouterProvider router={router} />
        <Toaster position="bottom-right" theme="dark" offset={20} gap={10} visibleToasts={4} />
      </TooltipProvider>
    </QueryClientProvider>
  </StrictMode>,
);
