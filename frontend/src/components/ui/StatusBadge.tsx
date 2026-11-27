export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const normalized = status.toLowerCase().replaceAll("_", "-").replace(/[^a-z0-9-]/g, "-");
  return <span className={`status-pill status-${normalized}`}>{label ?? status.replaceAll("_", " ")}</span>;
}
