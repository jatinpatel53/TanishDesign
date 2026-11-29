"use client";

import EmptyState from "@/components/ui/EmptyState";

/** Shown when a signed-in page fails to load (for example the API is down). */
export default function AppError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <EmptyState
      icon="activity"
      title="Something went wrong"
      action={
        <button type="button" onClick={reset} className="btn btn-primary">
          Try again
        </button>
      }
    >
      We could not load this page. Please try again in a moment.
    </EmptyState>
  );
}
