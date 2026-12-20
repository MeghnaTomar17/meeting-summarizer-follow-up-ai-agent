# Converra · Task 12 review

Functional baseline `0003f786290de511a5b03036c96cdddeb5e1986c`. Owner acceptance is pending. The public name replaces MannerAI in the interface. Older engineering records, local identifiers, package names, authentication channels and service configuration retain their existing names.

## Owner review

Keep Docker Desktop and the disposable stores running. They use tmpfs. If data is missing, stop the review and consult the existing Task 11C recovery procedure before making any changes. Do not migrate or recreate stores for this review.

If the application is running, open [the local product](http://127.0.0.1:5173/) in a separate private window to inspect the public entry without logging out of an existing session. If only infrastructure is running, use the repository root in PowerShell and the existing protected configuration.

```powershell
.\.venv\Scripts\python.exe .\scripts\task06.py start
```

Wait for `READY http://127.0.0.1:5173/login`. Keep the launcher open. Respect its memory and isolation checks. Do not run a second stack. If startup fails, the existing read-only diagnostic command is `.\.venv\Scripts\python.exe .\scripts\task06.py diagnose`. Do not share credentials or raw logs.

Use the existing Cedar account and records. These checks are observational. No new submissions, task transitions, retries, Gmail connection changes, sends or live generation are needed.

- [ ] At `/` check the mark, favicon, title, six feature tiles, four steps, labeled previews, security section and footer. Use the three section links. Tab through the page, expand the narrow menu, close with Escape and check focus.
- [ ] Open Get started, return home and open Sign in. Both entry points should offer Google only. Use the existing account once. The popup should close and Overview should appear. The external consent screen may still use the earlier name.
- [ ] Check active navigation, Add transcript, account menu, Settings and the logout affordance. Open and dismiss the menu using the keyboard. Confirm the full account address is readable inside it.
- [ ] Compare Overview totals and recent records with Meetings. Use the loaded-page title filter for Cedar and a nonexistent title, clear it, and check pagination if available. Open a record and return to the library.
- [ ] Open Add transcript. Enter `Layout review` and paste `Mira: The guide is ready.` Check the turn preview. Try tomorrow, then a time later today, and change between `Asia/Kolkata` and `America/Los_Angeles`. Check the date limit and immediate revalidation. A future occurrence must be blocked with “Meeting date and time cannot be in the future.” A historical value should clear it. Leave without submitting.
- [ ] Open Cedar Launch and Pilot. Inspect the processing and indexing states separately. Use arrow keys through all six tabs. Check summary topics, speaker labels, line breaks, suggested versus linked members, task status and deadlines, decision context, grouped insights and draft content. If a partial state exists, check the recovery scope without triggering it.
- [ ] For an existing unsent draft open Review for Gmail. Check connection status, suggestions, blank recipient entry and disabled send. Leave without approving or sending. For an already sent item only check its receipt. In Settings inspect account, workspace, connection and sign-out. Do not disconnect.
- [ ] Search for `Cedar offline mode`. Check result count, passage, source context and the source meeting link. Return to Intelligence and paste the question below. Check long-text wrapping. Explore evidence retrieves candidates. Leave Generate answer untouched during visual review.
- [ ] Use the local gallery’s answer and abstention images for the generated states. The compound question is “What did we decide about offline mode for Cedar, and is legal approval of the Cedar vendor contract confirmed?” Launch keeps offline mode disabled for version one. Pilot leaves legal approval unknown. Each citation must point to the corresponding meeting. “What is the catering budget?” should show neutral insufficient evidence even with candidates. Reserve any new generation for the agreed functional smoke.
- [ ] In Analytics compare current totals with the UTC completion history and expand exact counts. Reopening preserves an earlier completion event. Recompletion may add an event. Use the keyboard to inspect bars.
- [ ] Inspect mobile and desktop widths, actual 200% browser zoom, reduced motion, focus, contrast, wrapping, sticky tabs, back/forward and the unknown-route recovery link. Review loading, empty, error and partial states where available without interrupting services.

## Route and file map

Public and protected paths are unchanged. All page entries below are under `frontend/src/pages/`. No new product route or backend endpoint was added.

| Path | Files | Implementation |
| --- | --- | --- |
| `/` | `Landing/index.tsx`, `Landing/landing.css` | Extracted the public page, responsive section navigation, product walkthrough, synthetic meeting and evidence examples, Gmail approval flow, sample analytics, security and verified repository link. |
| `/login`, `/signup` | `Auth/index.tsx` | Centered Google-only entry, first sign-in explanation, busy, expired and retry states. |
| `/dashboard` | `Dashboard/index.tsx` | Four totals, meeting links, scheduled follow-ups, partial request handling, empty and loading states, shortcuts. Individual failures retain successful panels. |
| `/meetings` | `Meetings/index.tsx` | Library actions, local time with zone, partial attention label, existing page-local filters and paging. The list response lacks participants and original timezone. |
| `/upload` | `Upload/index.tsx` | Meeting details, expanded participants, transcript import and preview, invalid-field focus and occurrence error associations. Existing parser, server checks and submission key remain in place. |
| `/meetings/:meetingId` | `MeetingDetails/index.tsx` | Summary reading surface, transcript initials, task identity and completion states, decision rows, grouped insights, operation and index feedback. Draft review checks Gmail status and requires native confirmation showing recipients and subject after approval. Existing send, uncertainty and receipt handling remain authoritative. |
| `/search` | `Search/index.tsx` | Transcript search, result count, expandable passages, accurate score wording, source details and numbered accessible links. API results lack meeting title and occurrence. |
| `/intelligence` | `Intelligence/index.tsx` | Multiline question, explicit two-stage flow, preserved answer text, linked numbered sources, matching excerpt details, candidate groups and neutral abstention. Unknown meeting titles use a generic link. The existing development answer gate remains intact. |
| `/analytics` | `Analytics/index.tsx` | Historical UTC event chart first, labeled counts, keyboard and hover values, accessible tables, real current and historical series. |
| `/settings` | `Settings/index.tsx` | Read-only account, workspace, Gmail permission and status, disconnect confirmation and logout. Removed unavailable preference copy. Connection API provides a boolean, so no invented expiry state. |
| `*` and shared navigation | `frontend/src/routes/index.tsx` | Desktop rail, compact menu, keyboard dismissal, titles, focus, account access, session expiry notice and safe route-error fallback. |
| `/google-callback.html` | `frontend/public/google-callback.html` | Minimal branded return screen. Popup channel, state and code transfer unchanged. |

Shared files include `README.md`, `frontend/index.html`, `frontend/public/converra.svg`, `frontend/public/converra-mono.svg`, `frontend/src/components/ui/Brand.tsx`, `Icon.tsx` and `Excerpt.tsx` in that directory, and `frontend/src/styles.css`. The original C and arrow symbol doubles as the favicon. System fonts, a light canvas (#F7FAF9), ink (#142D35), teal (#0F766E), hover (#115E59), accent (#14B8A6) and mint (#E6F6F3) are shared. Secondary text and control borders use darker values (#526973 and #748785) for contrast. Native confirmations use browser styling. No new dependencies or third-party assets.

Test edits are `frontend/src/routes/ProtectedLayout.test.tsx` and `frontend/src/pages/{Analytics,Dashboard,Intelligence,MeetingDetails,Search,Settings}/<PageName>Page.test.tsx`, with each page name matching its directory. Coverage includes Escape focus, route registration, partial dashboard availability, event descriptions, distinct citations, abstention, recipient and subject confirmation, cancellation and accessible source naming. This report is `docs/operations/task12-converra-review.md`.

## Verification and boundaries

- Baseline counts of 1,065 backend and 101 frontend tests were owner-provided. This batch ran the frontend suite with one worker. The first run had 94 passes and seven failures around updated wording, route nesting and missing Gmail mocks. After updates 103 passed. A subsequent run had 101 passes and two failures involving a redundant status role and changed analytics copy. These were corrected. The final full run passed 104 tests across 16 files, no skips. The six Search tests passed again after the last accessible-label edit and are included in the 104.
- Selected offline backend unittest modules passed 125 tests, no skips. Scope covered auth routes, Gateway meetings and cross-meeting routes, analytics, meeting routes, cross-meeting answers and meeting domain services. AnyIO stream resource warnings and dependency deprecation warnings remain. React Router reports existing future-flag warnings. No full backend rerun or live acceptance.
- `npm.cmd --prefix frontend run typecheck`, `npm.cmd --prefix frontend run build` and `git diff --check` passed. Git may report Windows line-ending conversion notices. The frontend source, public assets, HTML metadata and README no longer contain the old product name.
- Local-only gallery `.mannerai/task12/index.html` pairs 19 views before and after at 1440 × 900 and 390 × 900. Full-page captures may be taller. Headless Edge used intercepted requests, a synthetic Google callback, original Cedar transcript lines and simulated responses including answers, analytics and delivery states. The separate preview builds simulated development answer availability. The ordinary production build retains its gate. No real account data or live model output was captured. The transient callback was exercised without a standalone screenshot. The final Search accessible-name correction has no visual effect.
- Edge checked the 19 views for document overflow at 320, 375, 390, 480, 640, 768, 1024, 1280, 1440 and 1920 CSS pixels. None detected. Axe reported no violations for the selected WCAG 2 A, AA and 2.1 AA tags at 1440 and 390. Keyboard checks covered compact menu Escape and focus at 320, account dismissal and citation navigation. Session expiration returned to sign-in. The 640 CSS pixel pass approximates reflow at 200% on a 1280 screen. Native browser zoom, full assistive technology testing, every transient state and other browser engines still need human review.
- Existing model variability, occasional first-attempt extraction failures, owner-verified individual-operation recovery and limits on grounding paraphrases remain. No changes to model settings, agents, authorization, storage, queues, migrations, task deadlines or transport contracts. No live inference, Gmail actions, deployment or Git checkpoint. The separate production work includes persistent storage, backups and restore, CI/CD, capacity, HTTPS, consent branding, verification and policies. Domain and trademark availability are unverified.
