/**
 * Tasks page — unified task management with form, progress, and history.
 */

import { useState } from "react";
import { CfVerification } from "../components/CfVerification";
import { TaskForm } from "../components/TaskForm";
import { TaskList } from "../components/TaskList";
import { TaskProgress } from "../components/TaskProgress";

export function TasksPage() {
  const [refreshTrigger, setRefreshTrigger] = useState(0);

  const handleTaskCreated = () => {
    setRefreshTrigger((prev) => prev + 1);
  };

  return (
    <div className="space-y-4">
      {/* Top row: form + CF + progress side by side */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2">
          <TaskForm onTaskCreated={handleTaskCreated} />
        </div>
        <div className="space-y-4">
          <CfVerification />
          <TaskProgress />
        </div>
      </div>

      {/* Task history */}
      <TaskList refreshTrigger={refreshTrigger} />
    </div>
  );
}
