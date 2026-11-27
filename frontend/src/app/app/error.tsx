"use client";

/** Shown when a signed-in page fails to load (for example the API is down). */
export default function AppError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <main className="mx-auto max-w-md px-6 py-16">
      <h1 className="text-2xl font-semibold text-brand">Something went wrong</h1>
      <p className="mt-4 text-slate-600">We could not load this page. Please try again in a moment.</p>
      <button
        type="button"
        onClick={reset}
        className="mt-6 rounded-md bg-brand px-4 py-2 font-medium text-white hover:opacity-90"
      >
        Try again
      </button>
    </main>
  );
}
