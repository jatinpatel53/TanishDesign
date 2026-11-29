import Link from "next/link";

import EmptyState from "@/components/ui/EmptyState";

export default function SignedInNotFound() {
  return (
    <EmptyState
      icon="search"
      title="Page not found"
      action={<Link href="/app" className="btn btn-primary">Go to your dashboard</Link>}
    >
      This page does not exist, or you do not have access to it.
    </EmptyState>
  );
}
