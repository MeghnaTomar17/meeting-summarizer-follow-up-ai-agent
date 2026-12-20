import { Link } from "react-router-dom";
import { Icon } from "./Icon";

export function Brand({ to = "/", className = "" }: { to?: string; className?: string }) {
  return <Link className={`brand ${className}`} to={to} aria-label="MannerAI home">
    <span className="brand-mark"><Icon name="wave" size={22} /></span>
    <span>Manner<span className="brand-light">AI</span></span>
  </Link>;
}
