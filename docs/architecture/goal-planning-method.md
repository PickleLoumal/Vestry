# Goal planning method

Reviewed against public institutional sources on 2026-10-07. The applicable
material comes from these firms' wealth-management and private-bank practices.
Vestry adapts their decision principles; it does not implement or claim access to
their proprietary portfolio models.

## Source principles and Vestry application

| Primary source | Relevant principle | Application in Vestry |
| --- | --- | --- |
| [J.P. Morgan: Goals-Based Planning](https://privatebank.jpmorgan.com/apac/en/services/investing/goals-based-investing) | The use of wealth determines its organization: liquidity, living needs, legacy and growth have different purposes. | Establish the desired outcome and the consequence of a shortfall before choosing measures. These purposes are lenses, not required Goal categories. |
| [J.P. Morgan: Organize your money with intent](https://privatebank.jpmorgan.com/nam/en/services/wealth-planning-and-advice/the-bucket-list-how-to-organize-your-money-with-intent) | Amount, horizon and importance shape the strategy, which can change over a lifetime. | Clarify material ambiguity in amount or timing; retain open-ended objectives. Do not turn planning dimensions into mandatory intake questions. |
| [J.P. Morgan: Create your investment strategy](https://www.chase.com/personal/investments/curriculum/create-your-investment-strategy) | Willingness to accept risk differs from the ability to bear it; money and time affect the feasible choices. | Assess loss capacity from resources and commitments, then quantify useful tradeoffs when the requested plan does not fit. |
| [Goldman Sachs: Investment Process](https://pwm.gs.com/apac/en-gb/what-we-do/investment-strategy/investment-process) | Goals, preservation, liquidity, horizon and personal circumstances inform a tailored strategy; stress tests examine different conditions. | Identify the material constraint and choose relevant scenarios. Factor selection belongs to the model's judgment, supported by evidence and the current catalog. |
| [Morgan Stanley: What Is a Financial Plan?](https://www.morganstanley.com/insights/articles/what-is-a-financial-plan) | Planning connects assets, liabilities, goals and tradeoffs; progress and changed circumstances inform revisions. | Explain what a monitoring threshold means for the next decision and when its basis needs review. |

## Runtime ownership

`goal-builder/SKILL.md` owns decision framing, factor selection and proposal
operations. Its planning principles connect the user's purpose, resources and constraints,
relevant uncertainty and useful monitoring. They guide judgment without prescribing
a questionnaire or a fixed analysis sequence. This is Vestry's synthesis, not a
quotation or an institutional standard.
The model chooses the calculations, factor count, combination, windows and
thresholds. Repeated indicators can be appropriate for repeated objectives;
extra indicators need additional decision value.

`pf-savings-goals` provides methods on demand. Its entry point points to
`funding-plan.md` for contributions and `savings-rate.md` for a rate adjustment.
Loading a contribution method no longer injects the rate-adjustment formulas.
Catalog semantics remain authoritative; institutional portfolio risk factors are
not interchangeable with Vestry's ledger metrics. Unsupported risks can remain
explicit analysis limitations rather than invented catalog entries.

Calculations preserve evidence, units, period and scenario assumptions. Goal
health and funding progress remain separate. Scenario arithmetic does not imply
a probability of success. One complete create proposal still includes any chosen
funding plan and account binding, with one approval and no automatic transfer.

## Acceptance

Review whether the selected measures explain this user's outcome, constraints and
possible action. Inspect formula meaning, time windows, threshold derivation,
overlap, and the difference between ledger observations and future assumptions.
Neither the number of factors nor variation for its own sake is a quality score.
Measure complete runtime latency alongside reasoning and evidence quality.

Skill-loading tests verify discovery and on-demand method delivery. They do not
prove model judgment. The previous single savings scenario is not sufficient
coverage for different Goal purposes; live provider validation remains separate.
