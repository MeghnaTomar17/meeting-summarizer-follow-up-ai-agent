import type { ParticipantRecord } from "../../services/meetingApi";

export interface SuggestedRecipient { name?: string | null; email?: string | null }

export type Resolution =
  | { kind: "address"; label: string; email: string; note: string }
  | { kind: "participant"; label: string; email: string; participant: string; note: string }
  | { kind: "participant-unconfirmed" | "participant-no-email" | "ambiguous" | "unresolved"; label: string; note: string };

const key = (value: string) => value.trim().toLowerCase();

// Explain how one AI-suggested recipient could be resolved. Nothing here sends or confirms
// anything: an address is only offered when the transcript contained it, or when the owner has
// confirmed it on a participant of this meeting. A name is never turned into an address.
export function resolveSuggestion(suggestion: SuggestedRecipient, participants: ParticipantRecord[]): Resolution {
  const name = suggestion.name?.trim() || "";
  const label = name || suggestion.email || "Unnamed recipient";
  if (suggestion.email) {
    return { kind: "address", label, email: suggestion.email, note: "Address stated in the transcript (unverified)." };
  }
  if (!name) return { kind: "unresolved", label, note: "No name or address was suggested." };
  const matches = participants.filter((person) =>
    [person.display_name, person.original_name, ...person.aliases].some((candidate) => key(candidate) === key(name)));
  if (matches.length > 1) {
    return { kind: "ambiguous", label, note: `${name} matches more than one participant. Rename or merge them in the Participants tab.` };
  }
  const person = matches[0];
  if (!person) {
    return { kind: "unresolved", label, note: `No address known for ${name}. Type an address below or add ${name} to the Participants tab with an email.` };
  }
  if (!person.email) {
    return { kind: "participant-no-email", label, note: `${person.display_name} is a participant but has no email. Add and confirm one in the Participants tab.` };
  }
  if (person.identity_state !== "confirmed") {
    return { kind: "participant-unconfirmed", label, note: `${person.display_name} has an email on file that you have not confirmed. Confirm it in the Participants tab to use it here.` };
  }
  return { kind: "participant", label, email: person.email, participant: person.display_name, note: `Confirmed address of participant ${person.display_name}.` };
}

export function appendAddress(current: string, email: string): string {
  const existing = current.split(",").map((value) => value.trim()).filter(Boolean);
  if (existing.some((value) => key(value) === key(email))) return current;
  return [...existing, email].join(", ");
}
