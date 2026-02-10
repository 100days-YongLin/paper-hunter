/**
 * AutoPaper Hunter — main application shell.
 */

import { useState } from "react";
import { TasksPage } from "./pages/TasksPage";
import { PapersPage } from "./pages/PapersPage";
import { SubscriptionsPage } from "./pages/SubscriptionsPage";
import { SettingsPage } from "./pages/SettingsPage";

type Page = "tasks" | "papers" | "subscriptions" | "settings";

const NAV_ITEMS: { key: Page; label: string; icon: string }[] = [
  { key: "tasks", label: "抓取任务", icon: "🔍" },
  { key: "papers", label: "论文库", icon: "📄" },
  { key: "subscriptions", label: "订阅", icon: "🔔" },
  { key: "settings", label: "设置", icon: "⚙️" },
];

function App() {
  const [page, setPage] = useState<Page>("tasks");

  return (
    <div className="min-h-screen bg-gray-50">
      <header className="bg-white border-b sticky top-0 z-10">
        <div className="max-w-7xl mx-auto px-4 h-12 flex items-center justify-between">
          <span className="text-sm font-bold text-gray-800 tracking-tight">
            📄 AutoPaper Hunter
          </span>
          <nav className="flex gap-1">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.key}
                className={`px-3 py-1.5 rounded text-xs font-medium transition-colors ${
                  page === item.key
                    ? "bg-blue-50 text-blue-700"
                    : "text-gray-500 hover:text-gray-800 hover:bg-gray-50"
                }`}
                onClick={() => setPage(item.key)}
              >
                {item.icon} {item.label}
              </button>
            ))}
          </nav>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 py-4">
        {page === "tasks" && <TasksPage />}
        {page === "papers" && <PapersPage />}
        {page === "subscriptions" && <SubscriptionsPage />}
        {page === "settings" && <SettingsPage />}
      </main>
    </div>
  );
}

export default App;
