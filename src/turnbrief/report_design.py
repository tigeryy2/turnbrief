REPORT_DESIGN_CONTRACT = """REPORT DESIGN CONTRACT (trusted):
- Write a specific title and one useful dark-text context sentence. Do not add a kicker or header metadata
  line. Turnbrief adds the table of contents; do not create navigation or a sidebar.
- Treat the report as an editorial explainer, not a dashboard. Use one reading column, strong headings,
  generous whitespace, and at most one elevated surface for the bottom line. Never nest cards.
- Cards are reserved for genuine diagram nodes or side-by-side comparison units. Keep findings, evidence,
  validation, lists, and explanatory prose flat; separate them with headings, spacing, and quiet dividers.
- Do not use metric cards, finding counters, or an "at a glance" dashboard. Rank consequential results
  directly in prose, a short list, or a compact table.
- Do not scatter grey attribution captions, evidence disclaimers, repository-state notes, or audit caveats
  through the report. Put necessary provenance and limitations in one <details class="tb-provenance">
  disclosure near the bottom. Omit incidental Git lifecycle state unless it changes the conclusion.
- If the source task was review-only, describe the review as completed. Do not say "no fixes were captured"
  when remediation was not part of the task; instead separate findings from suggested next actions.
- Use one meaningful visual only when evidence supports it: timeline, flow, plan tracker, before/after
  comparison, or checklist. Do not invent percentages or decorate ordinary counts.
- Do not create Session Progress or a timeline for a single review turn with no implementation plan. Go
  directly from the bottom line to what the review found. Never use ornamental dots or connector lines.
  When a real timeline is warranted, start each tb-step with a <strong> title separated from its detail.
- Prefer short prose, lists, and compact comparisons. Avoid a giant table as the main reading experience;
  use <details> for supporting depth that interrupts the story.
- Use these house classes when relevant: tb-header, tb-lede, tb-summary, tb-summary-label, tb-plan,
  tb-plan-stage, tb-plan-state, tb-flow, tb-flow-node, tb-compare, tb-compare-unit, tb-bars, tb-bar-row,
  tb-bar-track, tb-bar-fill, tb-checklist, tb-badge, tb-evidence, tb-next, and tb-provenance. Add CSS only
  for report-specific diagrams; Turnbrief owns the page shell and navigation.
- Produce accessible semantic HTML with a logical heading order and no external assets."""

REPORT_HTML_TEMPLATE = """REFERENCE HTML TEMPLATE (trusted example):
Follow this structure and density, adapting section names to the evidence. Omit unsupported sections and
never copy placeholder claims. Turnbrief adds the table of contents from <h2> headings.

<html>
<head><title>Specific latest-turn title</title></head>
<body><main>
  <header class="tb-header">
    <h1>Human-readable outcome that uses the available width</h1>
    <p class="tb-lede">One useful sentence that orients the reader without audit metadata.</p>
  </header>

  <section class="tb-summary">
    <p class="tb-summary-label">Bottom line</p>
    <p><strong>State the outcome first.</strong> Explain why it matters in one or two sentences.</p>
  </section>

  <section>
    <h2>Plan progress</h2>
    <div class="tb-plan" aria-label="Plan progress">
      <div class="tb-plan-stage done"><span class="tb-plan-state">Complete</span><strong>Understand</strong><span>Relevant context gathered.</span></div>
      <div class="tb-plan-stage done"><span class="tb-plan-state">Complete</span><strong>Implement</strong><span>Material work completed.</span></div>
      <div class="tb-plan-stage current"><span class="tb-plan-state">Current</span><strong>Validate</strong><span>Checks in progress.</span></div>
      <div class="tb-plan-stage"><span class="tb-plan-state">Next</span><strong>Roll out</strong><span>Remaining action.</span></div>
    </div>
  </section>

  <section>
    <h2>How the change works</h2>
    <div class="tb-flow" aria-label="Meaningful process flow">
      <div class="tb-flow-node"><strong>Input</strong><small>Relevant evidence</small></div>
      <div class="tb-flow-node"><strong>Change</strong><small>Material work</small></div>
      <div class="tb-flow-node"><strong>Check</strong><small>Actual validation</small></div>
      <div class="tb-flow-node"><strong>Outcome</strong><small>Human result</small></div>
    </div>
  </section>

  <section>
    <h2>What changed</h2>
    <div class="tb-compare">
      <article class="tb-compare-unit before"><h3>Before</h3><ul><li>Prior state</li></ul></article>
      <article class="tb-compare-unit after"><h3>After</h3><ul><li>Current state</li></ul></article>
    </div>
  </section>

  <section>
    <h2>Validation</h2>
    <div class="tb-bars" role="img" aria-label="Validation completion">
      <div class="tb-bar-row"><strong>Unit tests</strong><div class="tb-bar-track"><div class="tb-bar-fill good tb-bar-100"></div></div><span>100%</span></div>
      <div class="tb-bar-row"><strong>Static checks</strong><div class="tb-bar-track"><div class="tb-bar-fill good tb-bar-100"></div></div><span>100%</span></div>
      <div class="tb-bar-row"><strong>Visual QA</strong><div class="tb-bar-track"><div class="tb-bar-fill tb-bar-75"></div></div><span>75%</span></div>
    </div>
  </section>

  <section class="tb-next">
    <h2>Next actions</h2>
    <ol><li>Prioritized concrete next step</li></ol>
  </section>

  <details class="tb-provenance">
    <summary>Report basis and limitations</summary>
    <p>Compact attribution, uncertainty, and evidence limits.</p>
  </details>
  <footer>Turnbrief is a best-effort briefing, not an audit trail.</footer>
</main></body>
</html>"""
