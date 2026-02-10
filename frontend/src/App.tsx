/**
 * AutoPaper Hunter — main application shell.
 *
 * Provides a minimal layout with placeholder navigation for the three
 * primary pages: Tasks, Papers, and Subscriptions.
 */

import { useState } from "react";
import { TasksPage } from "./pages/TasksPage";
import { PapersPage } from "./pages/PapersPage";
import { SubscriptionsPage } from "./pages/SubscriptionsPage";

type Page = "tasks" | "papers" | "subscriptions";

function App() {
  const [page, setPage] = useState<Page>("tasks");

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Header */}
      <header className="bg-white shadow-sm border-b">
        <div className="max-w-7xl mx-auto px-4 py-4 flex items-center justify-between">
          <h1 className="text-xl font-bold text-gray-900">
            📄 AutoPaper Hunter
          </h1>
          <nav className="flex gap-4">
            <button
              className={`px-3 py-1 rounded text-sm font-medium ${
                page === "tasks"
                  ? "bg-blue-100 text-blue-700"
                  : "text-gray-600 hover:text-gray-900"
              }`}
              onClick={() => setPage("tasks")}
            >
              Tasks
            </button>
            <button
              className={`px-3 py-1 rounded text-sm font-medium ${
                page === "papers"
                  ? "bg-blue-100 text-blue-700"
                  : "text-gray-600 hover:text-gray-900"
              }`}
              onClick={() => setPage("papers")}
            >
              Papers
            </button>
            <button
              className={`px-3 py-1 rounded text-sm font-medium ${
                page === "subscriptions"
                  ? "bg-blue-100 text-blue-700"
                  : "text-gray-600 hover:text-gray-900"
              }`}
              onClick={() => setPage("subscriptions")}
            >
              Subscriptions
            </button>
          </nav>
        </div>
      </header>

      {/* Main content */}
      <main className="max-w-7xl mx-auto px-4 py-8">
        {page === "tasks" && <TasksPage />}
        {page === "papers" && <PapersPage />}
        {page === "subscriptions" && <SubscriptionsPage />}
      </main>
    </div>
  );
}

export default App;
