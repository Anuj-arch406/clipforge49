import { HTMLAttributes, forwardRef } from "react";
import { cn } from "@/lib/cn";

export const Card = forwardRef<HTMLDivElement, HTMLAttributes<HTMLDivElement>>(
  ({ className, children, ...props }, ref) => (
    <div
      ref={ref}
      className={cn("rounded-lg bg-card border border-elevated/50 p-4", className)}
      {...props}
    >
      {children}
    </div>
  ),
);
Card.displayName = "Card";

export function CardTitle({ className, children, ...props }: HTMLAttributes<HTMLHeadingElement>) {
  return (
    <h3 className={cn("text-sm font-medium text-text-secondary uppercase tracking-wide mb-3", className)} {...props}>
      {children}
    </h3>
  );
}
