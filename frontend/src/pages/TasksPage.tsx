/**
 * Tasks page — combines task form, task list, and real-time progress.
 *
 * Requirements: 13.1, 13.2, 13.3, 13.4
 */

import { useState } from "react";
import { TaskForm } from "../components/TaskForm";
import { TaskList } from "../components/TaskList";
import { TaskProgress } from "../components/TaskProgress";

export function TasksPage() {
  const [refreshTrigger, setRefreshTrigger] = useState(0);

  const handleTaskCreated = () => {
    setRefreshTrigger((prev) => prev + 1);
  };

  return (
    <div className="space-y-6">
      <h2 className="text-2xl font-bold text-gray-900">任务管理</h2>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Left column: form + progress */}
        <div className="space-y-6">
          <TaskForm onTaskCreated={handleTaskCreated} />
          <TaskProgress />
        </div>

        {/* Right column: task list */}
        <div>
          <TaskList refreshTrigger={refreshTrigger} />
        </div>
      </div>
    </div>
  );
}
