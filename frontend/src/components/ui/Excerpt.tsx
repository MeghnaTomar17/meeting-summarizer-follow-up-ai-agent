import { useId, useState } from "react";

export function Excerpt({ text }: { text: string }) {
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const long = text.length > 320;
  return <>
    <blockquote id={id}>{long && !expanded ? text.slice(0, 300) + "…" : text}</blockquote>
    {long && <button className="text-action" type="button" aria-controls={id}
      aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>{expanded ? "Show less" : "Show full excerpt"}</button>}
  </>;
}
