import { useEffect, useState } from "react";
import { Button } from "../../components/ui/Button";
import { meetingApi, type ParticipantRecord } from "../../services/meetingApi";
import { appendAddress, resolveSuggestion, type SuggestedRecipient } from "./recipientResolution";

// Helps the owner turn suggested recipients into addresses they type or confirm. It only fills the
// editable recipient field; approving and sending stay separate, explicit steps in the review form.
export function RecipientHelper({ meetingId, suggestions, value, onChange }: {
  meetingId: string; suggestions: SuggestedRecipient[]; value: string; onChange: (next: string) => void;
}) {
  const [participants, setParticipants] = useState<ParticipantRecord[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    meetingApi.listParticipants(meetingId)
      .then((result) => { if (active) setParticipants(result.items); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [meetingId]);

  if (suggestions.length === 0) {
    return <p className="field-hint">The draft has no suggested recipient. Enter the addresses you want to send to, or add people with confirmed emails in the Participants tab.</p>;
  }
  return <section aria-label="Suggested recipients" className="recipient-helper">
    <h4>Suggested recipients</h4>
    {failed && <p className="field-hint">Participants couldn’t be loaded, so only addresses from the transcript can be offered.</p>}
    <ul className="detail-list">
      {suggestions.map((suggestion, index) => {
        const resolution = resolveSuggestion(suggestion, participants ?? []);
        return <li key={`${resolution.label}-${index}`}>
          <strong>{resolution.label}</strong> <span className="field-hint">{resolution.note}</span>
          {"email" in resolution && <> <Button type="button" aria-label={`Add ${resolution.email} to recipients`}
            onClick={() => onChange(appendAddress(value, resolution.email))}>Add {resolution.email}</Button></>}
        </li>;
      })}
    </ul>
  </section>;
}
