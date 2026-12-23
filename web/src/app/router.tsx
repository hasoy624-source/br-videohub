import { createBrowserRouter } from "react-router";
import { AppShell } from "./AppShell";
import { RouteError } from "./RouteError";
import { CreatePage } from "@/features/create/CreatePage";
import { TasksPage } from "@/features/tasks/TasksPage";
import { LibraryPage } from "@/features/library/LibraryPage";
import { ComparePage } from "@/features/review/ComparePage";
import { ProjectsPage } from "@/features/projects/ProjectsPage";
import { ProjectPage } from "@/features/projects/ProjectPage";
import { AssetsPage } from "@/features/assets/AssetsPage";
import { MonitorPage } from "@/features/monitor/MonitorPage";
import { SettingsPage } from "@/features/settings/SettingsPage";
import { DevUiPage } from "@/features/dev/DevUiPage";

export const router = createBrowserRouter([
  {
    path: "/",
    element: <AppShell />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <CreatePage /> },
      { path: "tasks", element: <TasksPage /> },
      { path: "library", element: <LibraryPage /> },
      { path: "library/:videoId", element: <LibraryPage /> },
      { path: "compare", element: <ComparePage /> },
      { path: "projects", element: <ProjectsPage /> },
      { path: "projects/:projectId", element: <ProjectPage /> },
      { path: "assets", element: <AssetsPage /> },
      { path: "monitor", element: <MonitorPage /> },
      { path: "settings", element: <SettingsPage /> },
      { path: "dev/ui", element: <DevUiPage /> },
      { path: "*", element: <RouteError notFound /> },
    ],
  },
]);
