/** Sidebar destinations. Milestone labels drive honest empty states. */
export type NavItem = {
  id: string;
  label: string;
  path: string;
  /** Milestone that delivers this page. null = available now. */
  milestone: string | null;
  /** Page is built and working: no milestone badge is shown in the sidebar. */
  ready?: boolean;
};

export const NAV_ITEMS: NavItem[] = [
  { id: "dashboard", label: "Dashboard", path: "/", milestone: null },
  { id: "projects", label: "Projects", path: "/projects", milestone: null },
  { id: "processing", label: "Processing", path: "/processing", milestone: null },
  { id: "clips", label: "Clips", path: "/clips", milestone: null },
  { id: "editor", label: "Editor", path: "/editor", milestone: "M7" },
  { id: "captions", label: "Captions", path: "/captions", milestone: "M8", ready: true },
  { id: "brand", label: "Brand kits", path: "/brand", milestone: "Later" },
  { id: "calendar", label: "Calendar", path: "/calendar", milestone: "M9", ready: true },
  { id: "accounts", label: "Accounts", path: "/accounts", milestone: "M9", ready: true },
  { id: "analytics", label: "Analytics", path: "/analytics", milestone: "Later" },
  { id: "settings", label: "Settings", path: "/settings", milestone: null },
];
