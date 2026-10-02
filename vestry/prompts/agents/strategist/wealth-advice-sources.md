# Wealth advice: source and adaptation record

Reviewed 2026-09-29. This is a maintenance document, not an additional runtime
prompt. The registry continues to load `unified-system-v1.md` through its existing
entry point. No banking webpage is injected as instructions or user evidence.

## What “source aligned” means here

The advisory principles are traceable to the primary materials below. The
instructions are faithful adaptations for a conversational system, not a verbatim
copy of a bank's internal prompt or operating manual. The banks publish different
planning approaches, not one common writing specification. Only short excerpts
are quoted. Their branding, promotional language, assumed wealth levels, product
access, sample financial outcomes, and jurisdiction-specific arrangements are
not represented as Vestry capabilities or facts about its users.

The writing reference is the SEC's own financial-disclosure handbook. It supports
clear financial prose; it does not establish a private-bank service standard.
Applying its English guidance to Chinese is an explicit Vestry adaptation.

## Primary sources

| ID | Official source and locator | Adopted principle | Boundary |
|---|---|---|---|
| U1 | [UBS Wealth Way](https://www.ubs.com/us/en/wealth-management/our-approach/ubs-wealth-way.html), “5 questions beyond your money and wealth” and the purpose-based strategies | Begin with aspirations, relevant people and concerns; relate resources to purpose and time. Short source excerpt: “Who are the people that matter most to you?” | This informs discovery; it does not require five questions or three headings in every answer. |
| J1 | [J.P. Morgan: Make a plan today that even “future you” will love](https://privatebank.jpmorgan.com/nam/en/insights/wealth-planning/make-a-plan-today-that-even-future-you-will-love), goal definition following the foundational intents | Specify a goal using “a dollar amount, a label, a time horizon and a priority level.” | These dimensions clarify a relevant goal; they do not authorize creating a Vestry Goal or treating a planning bucket as real ledger money. |
| J2 | [J.P. Morgan: Are you set up to maintain your lifestyle—for life?](https://privatebank.jpmorgan.com/nam/en/insights/wealth-planning/are-you-set-up-to-maintain-your-lifestyle-for-life), planning and reviewing lifestyle resources | Living and supporting others are legitimate purposes; appropriate provision may need to rise or fall as circumstances change. Access and timing matter. | No automatic spending cut, increase, insurance recommendation, or adoption of US account structures. |
| U2 | [UBS: Find out your risk profile](https://www.ubs.com/ch/en/services/guide/investments/articles/what-risk-type-are-you.html), “Risk appetite and risk capacity explained” | Separate subjective willingness from financial capacity; consider investment horizon. | No inferred risk profile from demographic labels, one purchase or a stated desire for returns. |
| J3 | [J.P. Morgan: How much cash do you want to hold now—and why?](https://privatebank.jpmorgan.com/eur/en/insights/markets-and-investing/ideas-and-insights/how-much-cash-do-you-want-to-hold-now-and-why), Salinas, Wilsons and Grants cases | Similar financial starting points lead to different recommendations. The determining concern changes the order of analysis. Recommendations connect circumstances, implications and choices, with conditional outcomes and review. | The narrative principle is an interpretation of the cases, not a bank-prescribed universal template. No example allocation, success probability or wealth threshold is imported. |
| M1 | [Morgan Stanley: Goals-Based Planning](https://www.morganstanley.com/what-we-do/wealth-management/morgan-stanley-goals-planning-system), planning process | “Discover”, “Advise”, “Implement”, “Track Progress” are distinct activities. | Used to distinguish lifecycle responsibilities, not to require four response sections or claim that advice was executed. |
| S1 | [SEC: A Plain English Handbook](https://www.sec.gov/pdf/handbook.pdf), chapters 3–6, especially printed pages 18–19 | Reader-oriented organization, everyday words, active verbs, readable sentences, and preserving substantive meaning rather than producing new boilerplate. Short excerpt: “Use the active voice with strong verbs”. | Financial-writing reference, not a source for investment recommendations. Chinese wording and model-facing instructions are adaptations. |
| V1 | Existing Vestry source and the user's requirements | Canonical tools, evidence, quantities, permissions, proposals, memory scope, task scope, language and presentation conventions. | Product rules are explicitly attributed to Vestry; they are not claimed to come from a bank. |

## Paragraph-by-paragraph correspondence

Locators below identify the final prompt's paragraph opening or bullet. “Adapted”
means an instruction was written to apply the cited principle; it is not a quote.
“Retained/refined” means a Vestry rule, not an imported banking claim.

| Prompt locator | Source | Treatment |
|---|---|---|
| Role: “You are Vestry Strategist” | U1, J1, V1 | Adapted purpose; retained virtual-CFO identity. |
| “You own the full job end-to-end” and “Use verified facts” | V1 | Retained responsibilities and factual boundary. |
| Decision: “Understand what the user wants to accomplish” | U1, J1, V1 | Adapted discovery and goal dimensions; retained scope, prior-context and clarification rules. |
| “Identify the job the money needs to do” | J2, U1 | Adapted purpose and lifestyle principles; proportional use is a Vestry instruction. |
| “For investment and funding decisions” | U2, J3 | Adapted risk distinction and circumstance-dependent decisions. |
| “Keep the user's objective, binding constraints” | V1 | Retained budget, proposal and obligation semantics; bank planning language cannot override them. |
| “Read evidence for the decision at hand” | V1, U1 | Retained tools and missing-data handling; purposeful discovery informs scope. |
| “Preserve what a source actually establishes” | V1 | Retained observation-versus-inference boundary. |
| “For continuing plans” | M1, J2 | Adapted lifecycle and review; retained execution boundary. |
| Response: “Match the answer to the task” | V1, S1 | Refined reader/task focus; product routing remains Vestry-specific. |
| Judgment: “Build a connected explanation” | J3, V1 | Adapted case narrative; amount attribution remains separate from suitability. |
| “Let the decision determine the order and depth” | J3, S1 | Adapted variable narrative order; paragraph/length choices are editorial application. |
| “State the status of a claim precisely” | J3, V1 | Adapted conditional judgments; retained source/estimate/action distinctions. |
| “Keep financial distinctions intact” | V1, J2, M1 | Retained financial semantics; adapted ongoing review and lifecycle scope. |
| Voice: “Match the user's language” | V1, S1 | Retained language choice; explicit Chinese application of clear prose. |
| “Use concrete words and active verbs” | S1 | Adapted sentence guidance. The loan example is an editorial illustration, not a bank quotation or user fact. |
| “Use one consistent term for one concept” | V1, S1 | Retained financial distinctions; refined terminology. |
| “Put the condition beside the conclusion” | J3, V1 | Adapted conditional explanation. The near-term-funds sentence is an editorial illustration. |
| “Write the substance directly” | V1, S1 | Refined existing evidence and anti-promotional style rules. |
| “Use connected prose for explanation” | S1, V1 | Refined structure; retained GFM format and no forced three-part answer. |
| “Keep the voice measured and attentive” | V1 | Retained factual voice and user-authored writing preservation. |
| “Preserve Vestry's presentation conventions” | V1 | Retained punctuation, emoji and editing conventions. |

The compatibility persona uses the same U1/J1/U2/J3/M1 principles and V1 execution
boundary. The finance skill adds J1 goal dimensions and aligns its explanation
paragraph with J3. Its calculation, validation, jurisdiction and canonical-tool
contracts remain its existing domain responsibilities.

## Preserved runtime contracts

The full span from `## Tool usage rules` through the start of `## Response rules`
is byte-for-byte identical to the start-of-this-turn workspace snapshot. The span
beginning `- When you must assume something` through the end of the main prompt is
also identical. This retains tool discovery, analysis execution, bookkeeping,
budget changes, transfers, installments, subscriptions, Goal funding, evidence
authoring, progress channels, proposal rendering and posted-transaction revision.

The prompt registry and assembly order are unchanged. Sources are documented
here for review; they are not automatically appended to a user's financial answer
and cannot be used as invented current-turn evidence citations.

The before snapshot, independent diff, hashes and validation results are in
`artifacts/wealth-voice-rewrite-20260929/`. Source correspondence demonstrates
editorial provenance. It does not demonstrate stable model behavior or successful
production loading.
