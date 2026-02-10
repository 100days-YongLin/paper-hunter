/**
 * Subscriptions page — combines subscription management and failed papers handling.
 *
 * Provides:
 * - Subscription list with delete functionality
 * - Add subscription form
 * - Failed papers list with retry
 *
 * Requirements: 15.1, 15.2, 15.3, 15.4, 15.5
 */

import { useState } from "react";
import { SubscriptionList } from "../components/SubscriptionList";
import { SubscriptionForm } from "../components/SubscriptionForm";
import { FailedPapersList } from "../components/FailedPapersList";

export function SubscriptionsPage() {
  const [refreshTrigger, setRefreshTrigger] = useState(0);

  const handleSubscriptionCreated = () => {
    setRefreshTrigger((prev) => prev + 1);
  };

  return (
    <div className="space-y-6">
      <h2 className="text-2xl font-bold text-gray-900">订阅管理</h2>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Left column: form */}
        <div className="space-y-6">
          <SubscriptionForm onSubscriptionCreated={handleSubscriptionCreated} />
        </div>

        {/* Right column: subscription list */}
        <div>
          <SubscriptionList refreshTrigger={refreshTrigger} />
        </div>
      </div>

      {/* Full-width: failed papers */}
      <FailedPapersList refreshTrigger={refreshTrigger} />
    </div>
  );
}
