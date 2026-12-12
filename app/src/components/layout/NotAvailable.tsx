import { EmptyState } from "@/components/ui";

export function NotAvailable({ milestone, feature }: { milestone: string; feature: string }) {
  return (
    <EmptyState
      title={`${feature} is not available yet`}
      description={`Planned for ${milestone}. This page intentionally shows no sample data.`}
    />
  );
}
