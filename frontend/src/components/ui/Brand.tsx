import { Link } from "react-router-dom";

export function Brand({ to = "/", className = "" }: { to?: string; className?: string }) {
  return <Link className={`brand ${className}`} to={to} aria-label="Converra home">
    <img src="/converra.svg" width="36" height="36" alt="" />
    Converra
  </Link>;
}
