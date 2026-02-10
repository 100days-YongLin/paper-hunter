/**
 * Subscriptions page — manage periodic paper subscriptions.
 */

import { useState } from "react";
import { SubscriptionList } from "../components/SubscriptionList";
import { SubscriptionForm } from "../components/SubscriptionForm";

export function SubscriptionsPage() {
  const [refreshTrigger, setRefreshTrigger] = useState(0);

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-1">
          <SubscriptionForm onSubscriptionCreated={() => setRefreshTrigger((p) => p + 1)} />
        </div>
        <div className="lg:col-span-2">
          <SubscriptionList refreshTrigger={refreshTrigger} />
        </div>
      </div>
    </div>
  );
}
