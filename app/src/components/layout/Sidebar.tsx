import { NavLink } from "react-router-dom";
import { cn } from "@/lib/cn";
import { NAV_ITEMS } from "./nav";

export function Sidebar() {
  return (
    <aside
      className="flex h-full w-56 shrink-0 flex-col bg-sidebar border-r border-elevated/40"
      aria-label="Main navigation"
    >
      <div className="px-4 py-5 border-b border-elevated/40">
        <div className="text-base font-semibold tracking-tight text-text">CLIPFORGE</div>
        <div className="text-xs text-text-secondary mt-0.5">From hours to highlights.</div>
      </div>

      <nav className="flex-1 overflow-y-auto py-3 px-2">
        <ul className="space-y-0.5">
          {NAV_ITEMS.map((item) => (
            <li key={item.id}>
              <NavLink
                to={item.path}
                end={item.path === "/"}
                className={({ isActive }) =>
                  cn(
                    "flex items-center justify-between rounded-md px-3 py-2 text-sm transition-colors",
                    isActive
                      ? "bg-elevated text-primary font-medium"
                      : "text-text-secondary hover:bg-elevated/60 hover:text-text",
                  )
                }
                aria-current={undefined} /* NavLink sets aria-current="page" when active */
              >
                {({ isActive }) => (
                  <>
                    <span>{item.label}</span>
                    {item.milestone && !item.ready && (
                      <span className="text-[10px] uppercase tracking-wider text-text-secondary/70">
                        {item.milestone}
                      </span>
                    )}
                    {isActive && <span className="sr-only">(current)</span>}
                  </>
                )}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </aside>
  );
}
