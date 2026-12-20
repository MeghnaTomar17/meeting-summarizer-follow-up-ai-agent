export type IconName = "rail" | "close" | "branch" | "chevron" | "clock" | "menu" | "document" | "mail" | "shield" | "tasks" | "decision" | "upload" | "wave" | "check" | "account" | "grid" | "calendar" | "search" | "chart" | "plus" | "refresh" | "arrow" | "sparkles" | "settings";

const paths: Record<IconName, string> = {
  rail: "M3 4h18v16H3zM9 4v16",
  close: "M5 5l14 14M19 5 5 19",
  branch: "M5 8v5q0 5 5 5h5M5 12h6q5 0 5-5M2 5a3 3 0 1 0 6 0 3 3 0 1 0-6 0M13 5a3 3 0 1 0 6 0 3 3 0 1 0-6 0M15 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0",
  chevron: "m9 5 7 7-7 7",
  clock: "M12 7v5l3 2M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0",
  menu: "M3 5h18M3 12h18M3 19h18",
  document: "M5 3h10l4 4v14H5zM14 3v5h5M9 12h6m-6 4h4",
  mail: "M3 5h18v14H3zM3 6l9 7 9-7",
  shield: "M12 2l9 4v5q0 6-9 11-9-5-9-11V6zM8 12l3 3 5-6",
  tasks: "M3 6l2 2 4-5M12 6h9M3 16l2 2 4-5m3 3h9",
  decision: "M12 22V10m0 5 7-7m-5 0h5v5M12 12 5 5m0 5V5h5",
  upload: "M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5",
  wave: "M3 10v4m4-9v14m5-16v18m5-15v12m4-8v4",
  check: "M5 12l4 4L19 6",
  account: "M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-2c0-6 16-6 16 0v2",
  grid: "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z",
  calendar: "M7 3v3 M17 3v3 M4 8h16 M5 5h14a1 1 0 0 1 1 1v13H4V6a1 1 0 0 1 1-1Z",
  search: "m20 20-4.2-4.2 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Z",
  chart: "M4 19V5 M4 19h16 M8 15v-4 M12 15V7 M16 15V9",
  plus: "M12 5v14 M5 12h14",
  refresh: "M20 7v5h-5 M4 17v-5h5 M5.5 9A7 7 0 0 1 17 6l3 6 M4 12l3 6a7 7 0 0 0 11.5-3",
  arrow: "M5 12h14 M13 6l6 6-6 6",
  sparkles: "m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3Z M19 14l.9 2.1L22 17l-2.1.9L19 20l-.9-2.1L16 17l2.1-.9L19 14Z",
  settings: "M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Z M19.4 15a1.7 1.7 0 0 0 .34 1.88l.06.06-1.7 2.94-.09-.03a1.7 1.7 0 0 0-1.8.35l-.07.06h-3.4l-.02-.09a1.7 1.7 0 0 0-1.32-1.32l-.09-.02-1.7-2.94.06-.06A1.7 1.7 0 0 0 10 14.1l-.03-.09V10.6l.09-.02a1.7 1.7 0 0 0 1.32-1.32l.02-.09h3.4l.07.06a1.7 1.7 0 0 0 1.8.35l.09-.03 1.7 2.94-.06.06A1.7 1.7 0 0 0 19.4 15Z",
};

export function Icon({ name, size = 18, className }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg aria-hidden="true" className={className} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  );
}
