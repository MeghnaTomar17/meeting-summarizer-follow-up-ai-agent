import "./landing.css";
import { useEffect, useRef, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { Brand } from "../../components/ui/Brand";
import { Icon } from "../../components/ui/Icon";
import { useAuth } from "../../context/AuthContext";

function Start() {
  return <Link className="button button-primary" to="/signup">Get started <Icon name="arrow" /></Link>;
}

const outputs = [
  ["Summary", "Launch plan", "The team will ship the first version online only. Mira will share release notes before the pilot."],
  ["Tasks", "Share the release notes", "Mira volunteered to email the notes to Kai by December 21."],
  ["Decisions", "Offline mode deferred", "The first release will require a connection. Offline access stays off in version one."],
] as const;

function MeetingScene() {
  const [active, select] = useState(0);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  return <div className="story-frame">
    <div className="story-sheet">
      <header><img src="/converra.svg" alt="" width="26" height="26" />Cedar Launch <small>Illustrative workspace</small></header>
      <div className="story-body">
        <div className="conversation">
          <strong><Icon name="document" size={16} /> Transcript</strong>
          <div data-on={active !== 1}><b>Jonah</b>We decided to keep offline mode disabled in version one.</div>
          <div data-on={active !== 2}><b>Mira</b>I’ll email the release notes to Kai by December 21.</div>
        </div>
        <div className="derived">
          <div role="tablist" aria-label="Example meeting results">{outputs.map(([name], i) =>
            <button key={name} id={`example-${i}`} aria-controls="example-result" role="tab" aria-selected={i === active}
              tabIndex={i === active ? 0 : -1} ref={el => { buttons.current[i] = el; }}
              onClick={() => select(i)} onKeyDown={event => {
                const next = new Map([["ArrowRight",(i+1)%3],["ArrowLeft",(i+2)%3],["Home",0],["End",2]]).get(event.key);
                if (next !== undefined) { event.preventDefault(); select(next); buttons.current[next]?.focus(); }
              }}>{name}</button>)}</div>
          <section role="tabpanel" key={active} id="example-result" aria-labelledby={`example-${active}`} tabIndex={0}>
            <Icon name={active === 1 ? "tasks" : active === 2 ? "decision" : "branch"} size={22} />
            <h3>{outputs[active][1]}</h3><p>{outputs[active][2]}</p>
          </section>
        </div>
      </div>
      <footer><Icon name="mail" /> Follow-up draft ready for review</footer>
    </div>
  </div>;
}

const stages = [
  ["Add a transcript", "Upload TXT, VTT, SRT or JSON, or paste the conversation.", "Cedar Pilot · Transcript"],
  ["Generate meeting intelligence", "Background processing prepares five results. Review any operation that needs attention.", "Meeting results"],
  ["Review the results", "Check the original words and verify suggested names.", "Review an action item"],
  ["Act on commitments", "Track completion or approve a follow-up and explicitly send it through Gmail.", "Follow-up review"],
];

function Workflow() {
  const [active, select] = useState(0);
  return <section className="workflow wrap" id="how" tabIndex={-1}>
    <div><h2>How it works</h2>
      {stages.map(([label, description], i) => <button className="step" key={label} aria-pressed={active === i}
        aria-controls="stage" onClick={() => select(i)}><span>{i+1}</span><strong>{label}</strong><small>{description}</small></button>)}
    </div>
    <div className="stage-ground"><section id="stage" className="stage" key={active} aria-live="polite">
      <small>Illustrative workflow · {active+1} / 4</small><h3>{stages[active][2]}</h3>
      {active === 0 && <><p><b>Kai</b>　Jonah, can you send the pilot checklist?</p><p><b>Jonah</b>　I’ll send it to Mira by Tuesday.</p></>}
      {active === 1 && ["Summary", "Action items", "Decisions", "Insights", "Follow-up draft"].map(label =>
        <div className="demo-row" key={label}>{label}<Icon name="check" /></div>)}
      {active === 2 && <><blockquote>“I’ll send it to Mira by Tuesday.”</blockquote>
        <p>Send the pilot checklist to Mira</p><small>Suggested assignee · Jonah (unverified)</small></>}
      {active === 3 && <><p>Subject · Pilot checklist</p><p>Thanks for reviewing the pilot plan. Jonah will send the checklist by Tuesday.</p><small>Draft · Check recipients before approval</small></>}
    </section></div>
  </section>;
}

function Features() {
  return <section id="features" className="wrap" tabIndex={-1}>
    <div className="section-intro"><h2>Everything after the meeting,<br /> in one workspace.</h2>
      <p>Follow a conversation from the original words to the next action. Examples from the Cedar project.</p></div>
    <div className="mosaic">
      <article className="reading"><h3>Meeting summaries</h3><blockquote>“Let’s wait until the test account is working.”</blockquote>
        <div className="sample-link"><Icon name="branch" /> The checklist review is on hold until access is restored.</div>
      </article>
      <article className="commitments"><h3>Action items</h3>
        {["Prepare pilot brief", "Share release notes", "Send pilot checklist"].map((task,i) =>
          <div className="demo-row" key={task}><Icon name={i === 0 ? "check" : "clock"} />{task}<small>{i === 0 ? "Done" : `Dec ${20+i}`}</small></div>)}
      </article>
      <article className="agreement"><h3>Decisions</h3><blockquote>“We decided to use the blue banner for the Cedar pilot.”</blockquote><small>Cedar Pilot · Mira</small></article>
      <article className="ask-demo"><h3>Cross-meeting answers</h3><p>Which features made it into the launch and pilot?</p>
        <div className="reference">Offline mode stays off in version one. <b>[1]</b><br />The pilot uses a blue banner. <b>[2]</b></div>
        <small>[1] Cedar Launch　 [2] Cedar Pilot</small>
      </article>
      <article className="mail-demo"><h3>Follow-up drafts</h3>
        <div><small>Draft · Pilot next steps</small><p>Thanks for the feedback. We’ll update the banner before the pilot.</p></div>
        <small>Review recipients → Approve → Send</small>
      </article>
      <article className="insight-demo"><h3>Insights</h3><small>Open question</small><p>Has legal approved the Cedar vendor contract?</p></article>
    </div>
  </section>;
}

function Showcase() {
  return <>
    <section className="research-demo"><div className="wrap duo">
      <div><h2>Trace answers back to the source.</h2><p>Inspect the passages behind each claim. When the evidence is missing, Converra can decline to answer.</p></div>
      <article><small>Intelligence · Example</small><h3>Is Cedar available offline, and has legal approved the contract?</h3>
        <div className="reference">Offline mode is disabled in version one.<small>[1] Cedar Launch · Transcript</small></div>
        <div className="reference">Legal approval remains unknown.<small>[2] Cedar Pilot · Transcript</small></div>
      </article>
    </div></section>
    <section className="wrap duo analysis-story">
      <figure><figcaption>Completions per week · Sample data</figcaption>
        <div className="mini-plot">{[2,4,3,6,5,8].map((count,i) => <div key={i}>{count}<i style={{height: count * 11}} />W{i+1}</div>)}</div>
        <div className="split-count" /><small>28 completed tasks · 7 open</small>
      </figure>
      <div><h2>See commitments through.</h2><p>See what’s open today and how many tasks reached completion each week.</p></div>
    </section>
    <section className="wrap trust" id="security" tabIndex={-1}>
      <h2>Security and control</h2>
      <div><h3>Your workspace, your records.</h3><p>Sign in with Google. Access to meetings is scoped to your account.</p></div>
      <div><h3>Local inference.</h3><p>The local setup uses local models. Where processing runs depends on the deployment.</p></div>
      <div><h3>Review before sending.</h3><p>Gmail is optional and needs separate permission. Check recipients and content, approve, then choose to send.</p></div>
    </section>
  </>;
}

export default function Landing() {
  const { isAuthenticated } = useAuth();
  const [open, setOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const menu = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const update = () => setScrolled(window.scrollY > 8);
    update();
    window.addEventListener("scroll",update);
    return () => window.removeEventListener("scroll",update);
  }, []);
  if (isAuthenticated) return <Navigate to="/dashboard" replace />;
  const links = <><a href="#features">Features</a><a href="#how">How it works</a><a href="#security">Security</a></>;
  return <div className="public-site">
    <a className="skip-link" href="#intro">Skip to content</a>
    <header data-scrolled={scrolled} onKeyDown={e => {
      if (e.key === "Escape") { setOpen(false); menu.current?.focus(); }
    }}><div className="wrap mast">
      <Brand />
      <button className="button button-secondary menu-toggle" ref={menu} aria-controls="public-nav" aria-expanded={open} onClick={() => setOpen(!open)}><Icon name="menu" /> Menu</button>
      <nav id="public-nav" data-expanded={open} onClick={() => setOpen(false)}>
        <div>{links}</div><div><Link to="/login">Sign in</Link><Start /></div>
      </nav>
    </div></header>
    <main>
      <section id="intro" className="wrap" tabIndex={-1}>
        <div className="pitch"><span><Icon name="branch" /> AI meeting intelligence</span>
          <h1>From conversations <em>to clarity.</em></h1>
          <p>Turn meeting transcripts into summaries, decisions, action items and follow-ups. Find answers across the meetings behind them.</p>
          <div className="actions"><Start /><a className="button button-secondary" href="#how">See how it works</a></div>
        </div>
        <MeetingScene />
      </section>
      <Features /><Workflow /><Showcase />
      <section className="wrap last-call"><h2>Bring clarity to your next meeting.</h2><Start /></section>
    </main>
    <footer className="wrap">
      <div><Brand /><p>AI meeting intelligence and workflow automation.</p></div>
      <div><strong>Product</strong>{links}</div>
      <div><strong>Resources</strong><a href="https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent">GitHub</a></div>
      <div><strong>Account</strong><Link to="/login">Sign in</Link></div>
    </footer>
  </div>;
}
