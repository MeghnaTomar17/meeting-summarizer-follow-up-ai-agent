"""Gate D: follow-up recipient sanitization, grounding and mapping (IMP-01)."""

from __future__ import annotations

import importlib
import logging
import sys
import unittest
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
AI_SERVICE_ROOT = BACKEND_ROOT / "ai-service"
MEETING_ID = uuid.UUID("d146f98d-d557-4b89-a746-3e48e73d46b1")
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from shared.utils.recipients import (  # noqa: E402
    MAX_RECIPIENTS_PER_DRAFT,
    clean_name,
    sanitize_suggested_recipients,
)

TRANSCRIPT = (
    "Aarav: Priya, send the idempotency notes to Rohan. "
    "Rohan: You can reach me at Rohan.Gupta@Example.com or ask Neha."
)


def sanitize(*pairs, source=TRANSCRIPT):
    return sanitize_suggested_recipients(list(pairs), source_text=source)


class NameTests(unittest.TestCase):
    def test_names_are_cleaned_and_identifiers_or_placeholders_dropped(self) -> None:
        self.assertEqual(clean_name("  Priya   Mehta "), "Priya Mehta")
        self.assertEqual(clean_name("Priya\nMehta\x00"), "Priya Mehta")
        for bad in (None, "", "   ", "null", "N/A", "Unknown", "-", 5, "x" * 201,
                    "d146f98d-d557-4b89-a746-3e48e73d46b1"):
            with self.subTest(bad=str(bad)[:8]):
                self.assertIsNone(clean_name(bad))


class GroundingTests(unittest.TestCase):
    def test_only_an_address_present_in_the_transcript_survives(self) -> None:
        result = sanitize(("Rohan", "rohan.gupta@example.com"))
        self.assertEqual(result.recipients, [("Rohan", "rohan.gupta@example.com")])  # case-insensitive match
        self.assertEqual((result.ungrounded_email, result.invalid_email), (0, 0))

    def test_an_invented_address_is_dropped_to_a_name_only_suggestion(self) -> None:
        result = sanitize(("Priya", "priya@example.com"), ("Neha", "neha.verma@company.com"))
        self.assertEqual(result.recipients, [("Priya", None), ("Neha", None)])
        self.assertEqual(result.ungrounded_email, 2)

    def test_a_name_is_never_turned_into_an_address(self) -> None:
        self.assertEqual(sanitize(("Priya Mehta", None)).recipients, [("Priya Mehta", None)])

    def test_malformed_and_placeholder_emails_do_not_cost_the_recipient(self) -> None:
        for bad in ("", "N/A", "null", "Priya", "priya@", "not an email", "<priya@x.com>", "a@b", None, 7):
            with self.subTest(bad=str(bad)):
                result = sanitize(("Priya", bad))
                self.assertEqual(result.recipients, [("Priya", None)])
        self.assertEqual(sanitize(("Priya", "not an email")).invalid_email, 1)

    def test_a_real_address_is_not_attached_to_a_different_person(self) -> None:
        source = ("Priya's email is priya.m@example.com. " + "Filler text about other matters. " * 12 +
                  "Later Ravi joined the call.")
        result = sanitize(("Ravi", "priya.m@example.com"), ("Priya", "priya.m@example.com"), source=source)
        # Ravi is nowhere near that address, so it stays a name-only suggestion; Priya keeps it.
        self.assertEqual(result.recipients, [("Ravi", None), ("Priya", "priya.m@example.com")])
        self.assertEqual(result.unassociated_email, 1)
        # An address with no name is still fine, and a name inside the address counts as association.
        self.assertEqual(sanitize((None, "rohan.gupta@example.com")).recipients, [(None, "rohan.gupta@example.com")])

    def test_several_people_near_one_address_only_the_one_it_belongs_to_keeps_it(self) -> None:
        source = "Priya: My email is priya@example.com. Rahul will prepare the next report."
        result = sanitize(("Rahul", "priya@example.com"), ("Priya", "priya@example.com"), source=source)
        self.assertEqual(result.recipients, [("Rahul", None), ("Priya", "priya@example.com")])
        self.assertEqual(result.unassociated_email, 1)

    def test_a_name_that_merely_precedes_an_address_in_an_instruction_does_not_own_it(self) -> None:
        for source in (
            "Aarav: Rahul, please send the notes to ops-desk@example.com today.",
            "Aarav: Rahul asked Priya about it, her address is ops-desk@example.com.",
            "Karan: ops-desk@example.com is the shared mailbox. Rahul has access.",
            "Rahul left. Priya: my email is ops-desk@example.com",
        ):
            with self.subTest(source=source):
                self.assertEqual(sanitize(("Rahul", "ops-desk@example.com"), source=source).recipients, [("Rahul", None)])

    def test_an_address_the_transcript_ties_to_the_person_is_kept(self) -> None:
        for name, email, source in (
            ("Priya", "ops-desk@example.com", "Priya: my email is ops-desk@example.com."),
            ("Priya Mehta", "ops-desk@example.com", "Priya Mehta's address: ops-desk@example.com"),
            ("Priya", "ops-desk@example.com", "You can reach Priya at ops-desk@example.com."),
            ("Priya", "ops-desk@example.com", "ops-desk@example.com (Priya)"),
            ("Rohan Gupta", "rohan.gupta@example.com", "Please copy rohan.gupta@example.com on the notes."),
        ):
            with self.subTest(source=source):
                self.assertEqual(sanitize((name, email), source=source).recipients, [(name, email)])

    def test_an_address_without_a_name_is_review_only_but_must_be_in_the_transcript(self) -> None:
        # The draft keeps it as a suggestion; nothing is sent until the owner confirms the recipients.
        self.assertEqual(sanitize((None, "ops-desk@example.com"), source="mail ops-desk@example.com").recipients,
                         [(None, "ops-desk@example.com")])
        self.assertEqual(sanitize((None, "invented@example.com"), source="mail ops-desk@example.com").recipients, [])

    def test_shared_surnames_cannot_establish_a_different_persons_email(self) -> None:
        for address in ("rohan.gupta@example.com", "ops-desk@example.com"):
            with self.subTest(address=address):
                source = f"Rahul Gupta joined. Rohan Gupta's address: {address}."
                result = sanitize(("Rahul Gupta", address), ("Rohan Gupta", address), source=source)
                self.assertEqual(result.recipients, [("Rahul Gupta", None), ("Rohan Gupta", address)])
                self.assertEqual(result.unassociated_email, 1)

    def test_partial_local_part_matches_do_not_establish_identity(self) -> None:
        for name, address in (("Ann", "joann@example.com"), ("Gupta", "rohan.gupta@example.com"),
                              ("Rohan Sharma", "rohan.gupta@example.com")):
            with self.subTest(name=name, address=address):
                self.assertEqual(sanitize((name, address), source=f"Please copy {address}.").recipients,
                                 [(name, None)])

    def test_a_partial_name_in_an_explicit_introduction_is_not_a_complete_identity(self) -> None:
        address = "ops-desk@example.com"
        for name, source in (
            ("Gupta", f"Rohan Gupta's address: {address}. Rahul Gupta joined."),
            ("Rohan", f"{address} (Rohan Gupta). Rohan Sharma joined."),
        ):
            with self.subTest(name=name, source=source):
                self.assertEqual(sanitize((name, address), source=source).recipients, [(name, None)])

    def test_conflicting_named_claims_to_one_address_are_both_unresolved(self) -> None:
        address = "ops-desk@example.com"
        source = f"Priya Mehta's address: {address}. Rahul Gupta's address: {address}."
        result = sanitize(("Priya Mehta", address), ("Rahul Gupta", address), source=source)
        self.assertEqual(result.recipients, [("Priya Mehta", None), ("Rahul Gupta", None)])
        self.assertEqual(result.unassociated_email, 2)

    def test_a_substring_of_a_longer_address_is_not_grounding(self) -> None:
        source = "write to xrohan@example.com or rohan@example.com.au"
        self.assertEqual(sanitize(("Rohan", "rohan@example.com"), source=source).recipients, [("Rohan", None)])
        self.assertEqual(sanitize(("Rohan", "rohan@example.com.au"), source=source).recipients,
                         [("Rohan", "rohan@example.com.au")])

    def test_without_a_transcript_only_syntax_is_checked(self) -> None:
        self.assertEqual(sanitize(("A", "a@example.com"), source=None).recipients, [("A", "a@example.com")])
        self.assertEqual(sanitize(("A", "nope"), source=None).recipients, [("A", None)])


class StructureTests(unittest.TestCase):
    def test_empty_recipients_are_dropped_and_duplicates_collapsed(self) -> None:
        result = sanitize((None, None), (" ", "bad"), ("Priya", None), ("priya", None),
                          ("Rohan", "rohan.gupta@example.com"), (None, "ROHAN.GUPTA@example.com"))
        self.assertEqual(result.recipients, [("Priya", None), ("Rohan", "rohan.gupta@example.com")])
        self.assertEqual((result.dropped_empty, result.duplicates), (2, 2))

    def test_an_address_alone_is_a_valid_recipient(self) -> None:
        self.assertEqual(sanitize((None, "rohan.gupta@example.com")).recipients,
                         [(None, "rohan.gupta@example.com")])

    def test_the_list_is_capped_and_order_is_kept(self) -> None:
        result = sanitize(*[(f"Person {i}", None) for i in range(MAX_RECIPIENTS_PER_DRAFT + 5)])
        self.assertEqual(len(result.recipients), MAX_RECIPIENTS_PER_DRAFT)
        self.assertEqual(result.recipients[0], ("Person 0", None))
        self.assertEqual(result.truncated, 5)

    def test_no_recipient_at_all_is_a_valid_unresolved_draft(self) -> None:
        self.assertEqual(sanitize().recipients, [])


class MappingTests(unittest.TestCase):
    def setUp(self) -> None:
        for name in list(sys.modules):
            if any(name == p or name.startswith(p + ".") for p in ("app", "agents", "llm")):
                del sys.modules[name]
        for root in ("gateway-service", "meeting-service", "ai-service"):
            while str(BACKEND_ROOT / root) in sys.path:
                sys.path.remove(str(BACKEND_ROOT / root))
        sys.path.insert(0, str(AI_SERVICE_ROOT))
        self.mapping = importlib.import_module("app.domain_mapping")
        self.agent = importlib.import_module("agents.followup_agent")

    def _output(self, recipients):
        return self.agent.FollowUpAgentOutput.model_validate({"followups": [
            {"subject": "Notes", "body_html": "<p>Notes</p>", "recipients": recipients}]})

    def test_a_draft_with_bad_recipients_is_kept_with_valid_content_and_clean_suggestions(self) -> None:
        output = self._output([
            {"name": "Rohan", "email": "rohan.gupta@example.com"},
            {"name": "Priya", "email": "priya@invented.example"},
            {"name": "Neha", "email": "N/A"},
            {"email": "garbage"}, {}, "Aarav",
        ])
        draft = self.mapping.map_followup_output(output, meeting_id=MEETING_ID, source_text=TRANSCRIPT)[0]
        self.assertEqual(draft.subject, "Notes")
        self.assertEqual(draft.recipients, [])  # never auto-confirmed
        self.assertEqual([(s.name, s.email) for s in draft.suggested_recipients],
                         [("Rohan", "rohan.gupta@example.com"), ("Priya", None), ("Neha", None), ("Aarav", None)])

    def test_only_counts_are_logged_never_the_rejected_values(self) -> None:
        output = self._output([{"name": "Priya", "email": "secret-priya@invented.example"}])
        with self.assertLogs("app.domain_mapping", level=logging.INFO) as logs:
            self.mapping.map_followup_output(output, meeting_id=MEETING_ID, source_text=TRANSCRIPT)
        text = " ".join(logs.output)
        self.assertIn("ungrounded_email=1", text)
        self.assertNotIn("secret-priya", text)
        self.assertNotIn("Priya", text)

    def test_ambiguous_named_pair_keeps_the_draft_but_never_confirms_the_address(self) -> None:
        output = self._output([{"name": "Rahul Gupta", "email": "rohan.gupta@example.com"}])
        draft = self.mapping.map_followup_output(
            output, meeting_id=MEETING_ID,
            source_text="Rohan Gupta's address: rohan.gupta@example.com. Rahul Gupta will prepare the report.",
        )[0]
        self.assertEqual((draft.subject, draft.body_html), ("Notes", "<p>Notes</p>"))
        self.assertEqual(draft.recipients, [])
        self.assertEqual([(item.name, item.email) for item in draft.suggested_recipients], [("Rahul Gupta", None)])

    def test_the_prompt_asks_for_null_not_guesses(self) -> None:
        text = self.agent.FOLLOWUP_AGENT_INSTRUCTIONS.lower()
        for fragment in ("do not invent recipients", "set email to null unless that exact address appears",
                         "never build, guess or complete an address", '"email": null', "use [] when no recipient"):
            self.assertIn(fragment, text)
        schema = self.agent.FollowUpAgentOutput.model_json_schema()
        email = schema["$defs"]["FollowUpRecipient"]["properties"]["email"]
        self.assertNotIn("format", str(email))  # no 'email' format the decoder cannot enforce


if __name__ == "__main__":
    unittest.main()
