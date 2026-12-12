# PostgreSQL Analytics Regression Fixture

`backend.tests.test_analytics_postgres_integration` creates a deterministic,
synthetic analytics fixture only when the existing PostgreSQL integration guard
is explicitly enabled and validates the supplied disposable database identity.
The fixture is created during the test and removed by its teardown; it is not
inserted into a general development or production database.

## Fixture coverage

The fixture has eight owner-scoped meetings across several UTC weeks, plus one
meeting belonging to a second test owner. It includes synthetic user-entered
summary records, duplicate and differently cased topics, an empty topic array,
unexpected JSONB roots and array element types, an obsolete summary version,
action-item states and due dates, decisions, scheduled and sent follow-ups, and
speaker-labeled transcript segments. The topic assertion verifies normalization,
one-count-per-topic-per-meeting behavior, weekly grouping, latest-summary
selection, empty results, and owner isolation. Other analytics service
calculations run against the same fixture.

This is test data, not AI output or evidence of model inference. The sample does
not create `MeetingInsight` records: the current application has no authenticated
manual insight creation contract, and this fixture must not fabricate persisted
AI results. Recurring-blocker production data therefore still requires valid
insights from the supported processing path. `key_topics` is `NOT NULL` in the
current model/schema, so the integration fixture does not attempt to insert a
NULL value; empty arrays and malformed non-NULL JSONB values are covered.

## Safe invocation (not run by this document)

Use a dedicated PostgreSQL database whose name ends in `_disposable_test`. Set
all values explicitly in the current PowerShell process. The integration guard
requires the test URL, an explicit application `DATABASE_URL` for comparison,
and an operator-approved expected host, port, and database name. It refuses a
missing or mismatched identity and does not fall back to the repository `.env`.
The database must already have the required schema; the test does not apply
migrations or create/drop tables.

```powershell
$env:PYTHONPATH = "$PWD\backend;$PWD\backend\meeting-service"
$env:RUN_POSTGRES_INTEGRATION = "1"
$env:POSTGRES_INTEGRATION_TEST_DATABASE_URL = "<explicit disposable PostgreSQL URL>"
$env:DATABASE_URL = "<explicit application database URL for safety comparison>"
$env:POSTGRES_TEST_EXPECTED_HOST = "<approved disposable server host>"
$env:POSTGRES_TEST_EXPECTED_PORT = "<approved server port>"
$env:POSTGRES_TEST_EXPECTED_DATABASE = "<approved database name ending _disposable_test>"
$env:ANALYTICS_SAMPLE_FIXTURE_ID = "<new UUID reserved for this fixture run>"
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_analytics_postgres_integration -v
```

The fixture ID is a deterministic UUID namespace. Do not reuse an ID while a
prior run with that ID is active. The test refuses to overwrite a fixture whose
owner marker already exists. On normal completion, teardown deletes only the
known meeting IDs, organization and two fixture users, then closes its database
engine. A forced process termination can bypass teardown.

If teardown was interrupted, first reconnect only to the same approved
disposable target and confirm its identity. Replace `<fixture-uuid-hex>` below
with the lowercase hexadecimal form of the fixture UUID, then inspect matching
rows before executing the scoped cleanup. These statements are recovery
instructions, not part of test execution:

```sql
BEGIN;
DELETE FROM meetings
WHERE created_by IN (
    SELECT id FROM users WHERE email IN (
        'analytics-sample-<fixture-uuid-hex>@integration.invalid',
        'analytics-sample-other-<fixture-uuid-hex>@integration.invalid'
    )
);
DELETE FROM organizations
WHERE personal_owner_user_id IN (
    SELECT id FROM users WHERE email IN (
        'analytics-sample-<fixture-uuid-hex>@integration.invalid',
        'analytics-sample-other-<fixture-uuid-hex>@integration.invalid'
    )
);
DELETE FROM users
WHERE email IN (
    'analytics-sample-<fixture-uuid-hex>@integration.invalid',
    'analytics-sample-other-<fixture-uuid-hex>@integration.invalid'
);
COMMIT;
```

Never run the cleanup against an application or persistent database. The
unittest teardown is the normal cleanup path; the SQL is only for a confirmed
interrupted fixture on the dedicated disposable target.


## Phase 5 verification on 2026-12-12

The fixture ran on a fresh PostgreSQL 18 loopback cluster migrated through
`0017_participant_identity_policy`. It includes two transcript revisions for
one meeting. Previously that fixture returned nine transcripts for eight
owned meetings. The corrected query selects the latest revision before
applying the meeting limit or aggregating speaker labels.

| Measure | Expected | Observed |
| --- | --- | --- |
| Owner meetings / decisions | 8 / 4 | 8 / 4 |
| Open / completed tasks | 8 / 4 | 8 / 4 |
| Upcoming follow-ups | 2 | 2 |
| Meetings with a current transcript | 8 | 8 |
| Revised meeting | Riya, 1 segment | Riya, 1 segment |
| First fixture week | launch readiness 2, roadmap 1 | launch readiness 2, roadmap 1 |
| Historical task completion | unavailable | unavailable |
| Fixture users / meetings after teardown | 0 / 0 | 0 / 0 |
