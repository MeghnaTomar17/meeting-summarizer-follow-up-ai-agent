# Frontend Design & Product Experience Audit

**Checkpoint:** 2026-11-12
**Scope:** Source audit followed by frontend Design Milestones 1–3. Backend behavior was not changed.

## Executive summary

The frontend is a functional React 19 / TypeScript SPA with authenticated
dashboard, meeting list and details, transcript import, semantic search, and
analytics routes. Its API calls are centralized in a typed fetch client and
target the Gateway. The implementation has useful loading, error, empty, and
retry behavior on its data pages, and tests cover many of those states.

At the initial audit, the current system was a restrained light dashboard with
implicit spacing and few shared components. Design Milestone 2 has since
established a warm paper-and-cobalt visual foundation and shared primitives.
The full product is not yet redesigned: feature pages still contain local
markup, and dark mode is intentionally absent.

The first-run organization UUID issue was addressed in Design Milestone 1.
Search results still identify their source by meeting UUID because the current
search contract does not contain meeting title or date. Settings and
cross-meeting intelligence have no usable frontend route. These remain
product-scope gaps, not visual decoration tasks.

## Audit method and evidence

Inspected `frontend/package.json`, `frontend/index.html`, `frontend/src/routes/index.tsx`,
`frontend/src/main.tsx`, `frontend/src/context/AuthContext.tsx`, all page
components, API clients/types, `frontend/src/styles.css`, and frontend test
files. The source is the evidence for functionality and responsive rules; no
test suite was run for this audit.

The existing Vite development server started successfully at
`http://127.0.0.1:5173/` and was stopped after startup verification. The
computer-use browser inventory reported that browser access is unavailable
for this chat. Therefore no rendered page was visually inspected and no
desktop/mobile screenshots were captured. The Vite proxy defaults API requests
to `http://localhost:8000`; authenticated/data routes cannot show real account
data without the Gateway and a valid session. No external service was started
or contacted.

## Current frontend architecture

| Area | Current implementation |
| --- | --- |
| Application | React 19, TypeScript 5.8, Vite 6; mounted in `src/main.tsx`. |
| Routing | React Router 6.30 browser router in `src/routes/index.tsx`; auth pages are public and workspace routes sit under `ProtectedLayout`. |
| Authentication | `AuthContext` owns user state. `apiClient` holds access/refresh tokens in module memory, retries one 401 through refresh, and broadcasts session expiry. A hard browser reload does not restore the in-memory session. |
| API | Typed service modules call the Gateway through `apiClient`; base is `VITE_GATEWAY_API_URL` or `/api/v1`. Development `/api` proxy target is `VITE_DEV_GATEWAY_PROXY_TARGET` or `http://localhost:8000`. |
| UI composition | Pages retain feature-specific markup. Shared Button, PageHeader, Panel, StatusBadge, Icon, and StatePanel primitives are used by the shell/dashboard; broader migration remains. `src/features/*` files are placeholders. |
| Styling | One global `src/styles.css` defines semantic color, typography, spacing, radius, elevation, and focus tokens plus responsive page rules. Some feature-specific declarations remain literal. |
| Tests | Vitest + jsdom + Testing Library. Page and API tests mock service calls; the upload HTTP-contract test stubs `fetch`. They do not establish deployed Gateway, database, or service integration. |

## Route and page inventory

| Route | Access | Current experience and actual data behavior |
| --- | --- | --- |
| `/` | Redirect | Redirects to `/dashboard`. |
| `/login` | Public | Email/password form, client validation, loading, Gateway errors, signup link. |
| `/signup` | Public | Email/password form with minimum length validation and success state; account creation asks the user to sign in afterward. |
| `/dashboard` | Protected | Persisted overview metrics, up to five recent meetings, and up to five upcoming follow-ups; links to meeting details and explicit loading/error/retry/empty states. No inline filters or quick task actions. |
| `/meetings` | Protected | Paginated meeting library with total count, title search and processing-state filter on the currently loaded page, meeting/AI states, refresh, pagination, and loading/error/empty states. Filter scope is disclosed; no unsupported global search contract is implied. |
| `/meetings/:meetingId` | Protected | Summary-first workspace with six keyboard-operated tabs: Summary, Tasks, Decisions, Transcript, Insights, Follow-up. Uses typed Meeting APIs; persisted AI and current transcript indexing statuses are visible. Transcript segments show speakers/timestamps in a bounded reading region. Follow-up drafts are rendered as escaped plain text and require owner review; no send action exists. |
| `/upload` | Protected | One long form for meeting metadata plus local TXT/VTT/SRT/JSON parsing or editable JSON segments; submits normalized JSON via the authenticated atomic endpoint and idempotency key. Source file bytes are not uploaded. |
| `/search` | Protected | Explicit query submission, raw vector score labeling, transcript snippets, source meeting UUID, time range, detail link, validation/loading/error/retry/empty states, and stale-response suppression. No result pagination. |
| `/analytics` | Protected | Five roadmap chart panels using persisted APIs. Historical task-completion trend is honestly unavailable; current task counts are a snapshot; topic labels are exact normalized strings. Loading/error/retry/refresh/empty states. |
| `*` | Public fallback | Generic not-found placeholder. |

`Settings` has a source component that returns `null`, but it is not imported or
routed. There is no frontend route for cross-meeting intelligence. Navigation
exposes Overview, Meetings, Search, Analytics, and the persistent Add
transcript action. Upload remains within the protected route tree.

## Current visual and interaction findings

### Visual language

- The palette now uses a warm paper canvas, off-white surfaces, deep
  blue-green ink, and cobalt actions with semantic status colors.
- Typography uses local system fonts; there are no third-party font requests.
- Tokens cover semantic colors, typography, spacing, radius, elevation and
  focus. Some page-specific declarations remain to be consolidated.
- Layout uses a 1240px shell, restrained panels, inline SVG stroke icons, and
  active-route workspace navigation. No third-party icon or chart dependency
  is present.
- `prefers-color-scheme`, theme state, and dark tokens are absent. Motion is
  limited to hover color; reduced-motion handling is not defined.

### Responsive behavior found in CSS

- Viewport minimum is 320px.
- Dashboard metrics change from five columns to three at 1050px and two at
  640px. Analytics and dashboard content become single-column at 640px.
- The meeting library cards reflow at 640px; pagination stacks.
- The shell navigation wraps into a full-width row at 820px and uses a two-column
  layout for narrow phones; the
  account email is hidden below 430px. Detail metadata collapses to one column
  and search controls stack below 640px.
- These breakpoints are source-level evidence only; actual overflow, tap target
  spacing, and visual hierarchy at mobile sizes remain unverified without a
  browser screenshot.

### Accessibility and usability

- Positive foundations: document language and viewport are set; pages use
  headings, labels, table scopes, `time`, status/alert roles, explicit focus
  styles for links/buttons/inputs, and responsive table labels. Search score
  semantics and unavailable analytics are described honestly.
- The shared shell now has a skip-to-content link and active-route indication
  (`aria-current`). Rendered keyboard review remains pending.
- Meeting detail tabs use `tablist`/`tab`/`tabpanel`, `aria-controls`, roving
  `tabIndex`, and Arrow/Home/End behavior. A rendered keyboard and
  assistive-technology pass remains pending.
- Global focus-visible styling covers links, buttons and form controls,
  including the transcript textarea. No automated contrast or screen-reader
  audit has been run.
- The Upload page now retrieves the authenticated personal organization and
  does not display or request its UUID. The atomic submission contract and
  server-derived owner are unchanged.
- The login session is held only in memory; refresh loses local auth state and
  redirects protected pages to login. Do not persist tokens casually; decide
  the desired secure session model before changing this behavior.
- Search receives and shows `meeting_id` but not a human-readable title/date
  in its current response type. Preserve source provenance; if metadata is
  added, use one owner-scoped/batched contract rather than N+1 requests.
- Meeting list requests now ignore results from a superseded page request and
  restore the selected page, title query, and status filter through the
  details/back path. Search and status
  filtering are intentionally limited to the currently loaded server page;
  there is no global query/filter API contract.
- Upload import and manual JSON editor are both available, but the page is a
  dense, single long form. Transcript parsing, timestamps,
  timezone, participants, segment editing, limits, and submit status compete
  for attention. Use progressive disclosure and clear required/optional
  grouping without changing the atomic API contract.
- Data views are largely read-only. Tasks cannot be completed/edited from the
  UI; follow-ups remain drafts; no email is sent. Do not imply those actions
  exist in design work.

## Recommended design direction

The product identity is **Meeting Intelligence Studio**: warm, quiet reading
surfaces for source material; deep blue-green ink; cobalt for primary actions;
and a structured, traceable presentation of meeting work. The first foundation
uses platform system fonts to avoid remote font requests and extra dependencies.
The identity relies on information hierarchy and source provenance rather than
decorative gradients or copied competitor patterns.

### Implemented design foundation

- **Color tokens** in `frontend/src/styles.css`: canvas `#F3F2ED`, surface
  `#FFFEFA`, ink `#17292F`, muted `#596B70`, line `#DCE2DC`, cobalt
  `#3156B9` / hover `#25458F`, plus semantic success, warning, danger,
  informational, focus and surface tokens. A formal automated contrast audit
  remains outstanding.
- **Typography:** a local system stack (`Segoe UI Variable`, Aptos, Segoe UI)
  with separate body/display tokens, responsive headings, metadata sizing, and
  tabular numerals. No font is downloaded at runtime.
- **Spacing/layout:** a 4px spacing scale, 1240px content cap, responsive
  gutters, 12–24px radii, and restrained tokenized elevations.
- **Navigation:** a persistent workspace header with active route state,
  accessible labels, skip link, keyboard-visible focus, and responsive
  horizontal navigation. Add transcript is the consistent primary action.
- **Components:** `Button`, `PageHeader`, `Panel`, `StatusBadge`, `Icon`, and
  `StatePanel` under `frontend/src/components/ui`. These establish shared
  interaction and state styling; remaining pages are not yet fully migrated.
- **Iconography:** the shared `Icon` component uses a consistent 16/18px
  stroke style; primary navigation and actions retain text labels. No icon
  dependency is installed.
- **Motion:** short, purposeful transitions and reduced-motion handling.
- **Responsive:** define and test 1440, 1024, 768, 390, and 320px widths. Make
  navigation, table/list conversion, long transcript segments, charts, focus,
  and form validation explicit test cases.
- **Theme:** implement semantic light tokens first. Add dark mode only after
  all surfaces, status colors, overlays, charts, and focus styles use semantic
  tokens and contrast has been checked. No theme support exists today.

## Prioritized design roadmap

### P0 — Make primary use clear and accessible

1. **Complete:** personal-organization loading/retry and global Add transcript
   action use the existing authenticated contract; owner identity stays
   server-derived.
2. **Partial:** skip link, active route and visible form focus are in place.
   Keyboard-complete detail tabs, formal contrast verification, and
   assistive-technology review remain.
3. **Complete:** prevent stale meeting-list page responses from replacing
   newer page data; restore the selected page when returning from Details.

### P1 — Establish the product visual system and key workflows

1. **Foundation complete:** semantic tokens, shared UI primitives, shell, auth
   surfaces, and dashboard visual foundation are implemented. Migrate the
   remaining feature pages consistently.
2. Simplify transcript import into clear meeting-details and transcript steps
   or grouped sections, while preserving local parsing and atomic normalized
   JSON submission.
3. **Implemented foundation:** summary-first Details workspace, processing and
   indexing visibility, keyboard navigation, scan-friendly transcript,
   explicit AI/source labeling, and review-only follow-up drafts. Visual QA
   and further polish remain pending.
4. Give search results human-readable source meeting metadata only through an
   owner-scoped batch/API contract; keep raw score interpretation and source
   links truthful. Do not issue per-result API calls.
5. **Dashboard foundation complete:** overview uses actual metrics, recent
   meetings and follow-ups. Continue with usability refinement while keeping
   analytics honest about snapshots and unavailable history.

### P2 — Product polish and breadth

1. Add carefully reduced motion, branded iconography, chart labels/tooltips,
   and consistent hover/focus/empty transitions.
2. Add dark theme after light-token coverage and contrast checks.
3. Add meeting filters only when corresponding API query contracts exist;
   build Settings and cross-meeting interfaces only when their actual user
   workflows and contracts are in scope.

## Design milestones

The Upload page now retrieves the current user's personal organization through
the existing authenticated route and uses its ID internally in the existing
atomic submission payload. The UUID is not displayed or manually entered, and
the owner remains server-derived. Workspace loading, missing/error/retry,
submission and idempotency behavior are covered by the frontend suite. The
protected workspace shell exposes a persistent Add transcript link and wraps
its nav on narrow screens. The full frontend suite passed 64 tests across 11
files; typecheck and build passed. The actual Gateway and PostgreSQL were not
part of these tests.

**Milestone 2 — design foundation and dashboard:** implemented. The shell now
has active-route styling, skip-to-content, visible focus, responsive
navigation, and a consistent Add transcript action. The dashboard combines
persisted overview counts with recent meetings and scheduled follow-ups from
existing APIs; no synthetic activity or statistics were added. Loading, error,
empty, and retry states remain explicit. Focused dashboard/auth-shell tests
passed 10 tests. Full frontend test, typecheck and build results are recorded
in the engineering log. Browser access was unavailable during implementation,
so desktop/tablet/mobile screenshots and rendered visual review are not
claimed. Phase 14 remains in progress.

**Milestone 3 — Meeting Library and Meeting Workspace:** implemented. The
library uses API-backed totals and card rows with real scheduled/created dates,
meeting state, and AI processing state. Title search and processing filters
apply only to the current server page, which is stated in the interface. Page
requests are fenced against stale responses, and the selected page, query, and
filter are restored when returning from a meeting. Details now opens on the AI
summary; metadata,
AI and indexing status, tasks, decisions, transcript, insights, and follow-up
drafts use existing API fields. The section tabs support ArrowLeft/ArrowRight,
Home/End, roving focus, active state, and narrow-screen horizontal scrolling.
Transcript text is rendered unchanged with speaker and timestamp labels in a
bounded reading pane. No duration, unreturned metadata, inferred assignee name,
or new transcript search was added. Focused list/details tests passed 20 tests;
full suite/typecheck/build are reported in the current checkpoint. Browser
access remains unavailable, so screenshots and visual runtime verification
are still pending. Final local verification passed 69 frontend tests across 11
files, typecheck, and production build.

## Verification boundary

Source inspection and successful builds do not prove rendered visual quality.
Browser access was unavailable, so screenshots and rendered desktop/tablet/
mobile inspection are absent. The dashboard’s network calls are tested with
mocks; deployed Gateway data and PostgreSQL transaction behavior remain
unverified. Remaining design gaps include a formal contrast audit, keyboard
arrow-key behavior for detail tabs, accessibility review with assistive
technology, and consistent migration of all existing pages to shared
primitives.

## Milestone 4 — Search, cross-meeting evidence, and Analytics

Semantic search presents returned transcript text without alteration, raw
score semantics, source segment/speaker references, transcript time, and an
authenticated link to the meeting workspace. The Search contract returns
meeting/transcript/chunk IDs but no title/date. Those IDs are kept in an
expandable provenance disclosure; no extra per-result calls or fabricated
meeting metadata were added.

The protected “Intelligence” workspace calls the existing owner-authenticated
evidence endpoint and presents current transcript excerpts plus structured
meeting/task/decision/insight records. Each source links to its meeting. This
is evidence retrieval, not generated question answering: answer generation
remains unavailable behind the parked Phase 7.1 fail-closed budget gate.

Analytics includes persisted overview totals, weekly meeting and decision
counts, a current task snapshot, exact persisted topic counts, recurring
blocker evidence links, and bounded per-meeting speaker segment counts. It
states that completion history is unavailable and speaker labels are not
cross-meeting identities. Tests mock the APIs; authentication is inherited
from the shared API client and protected shell. No deployed integration is
claimed.

Focused tests passed 16 tests across 4 files; the full frontend suite passed
75 tests across 13 files. Typecheck, production build, and `git diff --check`
passed. Browser access was unavailable for this milestone: responsive CSS was inspected in source, but rendered
screenshots, on-device keyboard, contrast, and assistive-technology review
remain outstanding.

## Milestone 5 — Authentication, Settings, and accessibility corrections

Login and Signup now use the shared workspace brand treatment. Password
visibility is a labeled keyboard-operable control; form submission exposes
busy state, and validation errors are programmatically associated with the
affected field where identifiable. Existing auth API fields and session
behavior are unchanged.

Settings is now mounted inside the authenticated shell. The existing
`PATCH /users/me` contract supports email updates; the existing personal
organization endpoint supplies a workspace name and owner role. The UI hides
the organization ID. It offers the existing logout action and labels
preferences and remote-session management unavailable, without fake controls.

A contrast calculation identified the old `muted-soft` token as 3.80:1 on
white. It was changed to `#5b6d73`, measuring 5.36:1 on the raised white
surface and 4.83:1 on the canvas. Other sampled text tokens also exceeded
4.5:1 on their intended light surfaces. This sampled calculation is not a
complete WCAG audit. Semantic headings, native form controls, skip navigation,
visible focus, tab keyboard behavior, and asynchronous status/error roles are
present; no dialog exists in these routes.

The CSS defines compact layouts at 1050, 820, 720, 640, and 430 pixel
breakpoints. Browser access remains unavailable, so visual inspection and
desktop/tablet/mobile screenshots could not be captured. Responsive behavior
is source-reviewed only. Formal screen-reader/assistive-technology testing,
manual keyboard traversal across every page, and full WCAG evaluation remain
open. No production-ready or WCAG-compliance claim is made.

Validation: the protected-route module passed 3 tests, and the full frontend
suite passed 82 tests across 15 files. `npm run typecheck`, `npm run build`,
and `git diff --check` passed. These are mock/in-process frontend checks;
deployed service integration and rendered browser review remain unverified.

## Phase 6 completion update (2026-12-18)

Code changes: a route announcer updates `document.title` per route and moves
focus to `#main-content` after in-app navigation; long text, code, tables and
media are constrained to avoid horizontal overflow; touch targets are at least
44px at 430px and below; forced-colors focus styles were added.

Not run in this pass (by owner request): unit tests, typecheck, build, browser
screenshots, screen-reader testing. Rendered visual evidence and real Gateway
integration remain open; no WCAG-compliance claim is made.
