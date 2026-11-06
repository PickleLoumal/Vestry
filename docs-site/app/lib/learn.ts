import type * as PageTree from "fumadocs-core/page-tree";

export type LearnSection = {
  bullets?: string[];
  paragraphs: string[];
  takeaway?: string;
  title: string;
};

export type LearnLesson = {
  description: string;
  docsHref: string;
  docsTitle: string;
  introduction: string[];
  number: string;
  sections: LearnSection[];
  slug: string;
  title: string;
};

export type LearnChapter = {
  description: string;
  lessons: LearnLesson[];
  number: string;
  title: string;
};

export const learnChapters: LearnChapter[] = [
  {
    number: "01",
    title: "Financial intelligence",
    description:
      "Learn how Vestry turns financial context into answers you can inspect and actions you control.",
    lessons: [
      {
        number: "01",
        title: "What financial intelligence is",
        description:
          "Why a useful financial answer needs more than a capable model.",
        slug: "what-financial-intelligence-is",
        docsHref: "/docs/vestry-intelligence/overview",
        docsTitle: "Vestry Intelligence overview",
        introduction: [
          "Let’s start with a familiar question: “Can I afford this?”",
          "A general AI model can suggest what to consider. But it cannot answer responsibly without knowing your current balances, regular cash flow, and existing commitments.",
          "It also needs personal context. What are you protecting? Which tradeoffs are acceptable? What has it learned about the way you make decisions? Vestry can carry selected preferences and prior context through Memory instead of making you explain them again in every conversation.",
          "Financial intelligence begins when reasoning is connected to both your financial reality and the personal context that gives it meaning.",
        ],
        sections: [
          {
            title: "Think about navigation",
            paragraphs: [
              "Imagine asking for directions across a city. A good navigator can compare routes and explain the tradeoffs. It still needs a current map, your destination, and live information about the road.",
              "Financial decisions work the same way. The model helps reason about the route. Your ledger describes where you are. Your goals, preferences, and responsibilities describe where you want to go and which routes are unacceptable. Memory carries the personal context that should remain useful from one conversation to the next. Financial tools measure the distance between your current position and that destination.",
            ],
          },
          {
            title: "A financial answer has three jobs",
            paragraphs: [
              "Most useful requests combine three different kinds of work:",
            ],
            bullets: [
              "Establish what is true now from current financial records.",
              "Model what could happen under stated assumptions.",
              "Keep analysis separate from any change to your financial data.",
            ],
          },
          {
            title: "What Vestry adds",
            paragraphs: [
              "Vestry connects a reasoning model to your ledger, specialized financial tools, selected memories, evidence, and approval boundaries.",
              "The ledger establishes current financial facts. Memory carries useful personal context, such as a preference for conservative assumptions or a responsibility that should shape future recommendations.",
              "The result is not simply a more confident answer. It is an answer whose important facts and calculations can be inspected, and whose suggested actions remain under your control.",
            ],
            takeaway:
              "The model reasons about the decision. Vestry keeps that reasoning connected to your financial reality and the personal context behind it.",
          },
        ],
      },
      {
        number: "02",
        title: "The Financial Harness",
        description:
          "The system around the model that makes financial work reliable.",
        slug: "the-financial-harness",
        docsHref: "/docs/getting-started/concepts",
        docsTitle: "Core concepts",
        introduction: [
          "Now that we have separated reasoning from financial truth, we can look at the system that connects them.",
          "Vestry calls this the Financial Harness.",
        ],
        sections: [
          {
            title: "The cockpit, not the pilot",
            paragraphs: [
              "Think about an aircraft cockpit. The pilot contributes judgment, but the cockpit supplies instruments, controls, operating limits, and a flight recorder.",
              "The Financial Harness plays a similar role. The model interprets your request. The harness supplies the financial context, tools, rules, permissions, and history needed to complete the work safely.",
            ],
          },
          {
            title: "What the harness provides",
            paragraphs: ["Each part solves a different problem:"],
            bullets: [
              "Context connects the request to the right records and intentions.",
              "Financial tools retrieve and calculate under explicit rules.",
              "Evidence connects important claims to their sources.",
              "Verification checks those connections before publication.",
              "Controls keep reading, proposing, and applying changes distinct.",
              "History makes the work reviewable later.",
            ],
          },
          {
            title: "Why the combination matters",
            paragraphs: [
              "A model could divide a target by twelve and call the result a plan. The harness can also check whether the contribution fits your cash flow, whether your reserve remains intact, and which obligations compete for the same money.",
              "The model still does the reasoning. The harness supplies typed observations, calculation results, and the execution authority selected for the task. Deterministic verification checks attribution integrity; it does not guarantee every semantic judgment or future outcome.",
            ],
            takeaway:
              "The Financial Harness turns model capability into controlled financial work.",
          },
        ],
      },
      {
        number: "03",
        title: "Financial context",
        description:
          "What Vestry knows, where it came from, and which source should win.",
        slug: "financial-context",
        docsHref: "/docs/vestry-intelligence/overview",
        docsTitle: "Vestry Intelligence overview",
        introduction: [
          "Better answers usually need better context. The important part is not simply adding more.",
          "A current balance, an old conversation, a long-term goal, and a web article can all be useful. They do not have the same authority.",
        ],
        sections: [
          {
            title: "Think about a working desk",
            paragraphs: [
              "Imagine laying everything for a decision on one desk. Your ledger contains current financial records. The conversation contains the question you are working through. Memory carries selected preferences. Skills provide methods. Files and web sources add material for this particular task.",
              "Vestry can work across the whole desk without pretending every document is the same kind of truth.",
            ],
          },
          {
            title: "Use each source for its job",
            bullets: [
              "Use the ledger for current balances, transactions, budgets, goals, and obligations.",
              "Use the conversation for the current request and temporary assumptions.",
              "Explain durable goals and constraints in Chat, and review what is saved in Memory.",
              "Use Memory for selected preferences and reusable context.",
              "Use Skills for a repeatable way to approach the work.",
              "Use files and web sources for task-specific or external information.",
            ],
            paragraphs: [
              "If an old memory and the current ledger disagree about a balance, the ledger wins. The memory may still explain why that balance matters.",
            ],
          },
          {
            title: "Context should stay current",
            paragraphs: [
              "For a major plan, Vestry might combine current liquidity and cash flow from the ledger with a reserve preference from Memory and a target date from the conversation.",
              "That separation lets Vestry update the financial facts without losing the intention behind them.",
            ],
            takeaway:
              "Use durable context to explain priorities. Use current financial records to establish the present.",
          },
        ],
      },
      {
        number: "04",
        title: "Tools that understand money",
        description:
          "Why Vestry calculates through financial tools instead of generated arithmetic.",
        slug: "tools-that-understand-money",
        docsHref: "/docs/developer-tools/tools",
        docsTitle: "Financial tools",
        introduction: [
          "Language models are good at understanding ambiguous requests. They are not financial databases or accounting engines.",
          "When Vestry needs a balance, cash-flow series, budget forecast, or goal evaluation, it calls a tool built for that job.",
        ],
        sections: [
          {
            title: "Arithmetic is only part of the problem",
            paragraphs: [
              "A transfer between your own accounts should not become income or spending. A credit-card payment reduces a liability; it should not recreate the original purchase. A foreign-currency balance needs both native and reporting context.",
              "These are financial meanings, not just mathematical operations.",
            ],
          },
          {
            title: "Tools carry the rules",
            bullets: [
              "Ledger tools retrieve typed financial records.",
              "Quant tools calculate metrics such as net worth, cash flow, runway, and savings rate.",
              "Planning tools compare budgets, goals, and scenarios.",
              "Proposal tools prepare structured changes for review.",
            ],
            paragraphs: [
              "A tool result can include the value, period, currency, source records, calculation method, and warnings. That gives the model something dependable to interpret.",
            ],
          },
          {
            title: "The model still has a job",
            paragraphs: [
              "Tools do not decide what matters to you. The model chooses which work is relevant, connects the results to your question, and explains the tradeoffs.",
              "This division is useful: tools establish financial facts and calculations; the model turns them into a decision you can understand.",
            ],
            takeaway:
              "The model chooses and explains the work. Financial tools establish the values the work depends on.",
          },
        ],
      },
      {
        number: "05",
        title: "Evidence and uncertainty",
        description:
          "How to see what supports an answer and what remains unknown.",
        slug: "evidence-uncertainty-and-control",
        docsHref: "/docs/vestry-intelligence/evidence",
        docsTitle: "Evidence and verification",
        introduction: [
          "A financial answer can sound precise even when one of its assumptions is weak.",
          "Evidence helps you distinguish what was measured, what was calculated, what you supplied, and what came from an external source.",
        ],
        sections: [
          {
            title: "Think about a receipt",
            paragraphs: [
              "A receipt does not tell you whether a purchase was wise. It tells you what happened and gives you something concrete to inspect.",
              "Evidence plays a similar role in Vestry. It connects an important value or claim to the record, calculation, statement, or source that supports it.",
            ],
          },
          {
            title: "Different claims need different support",
            bullets: [
              "Current balances should come from ledger records.",
              "Calculated values should point to the financial result that produced them.",
              "Your intentions and assumptions should remain identified as user input.",
              "External prices or guidance should retain their publisher and a confirmed publication date when available; fetch time has a different meaning.",
              "Recommendations should show the facts and assumptions they combine.",
            ],
            paragraphs: [
              "These claims can appear in the same answer. They should not look like the same kind of certainty.",
            ],
          },
          {
            title: "Verification has limits",
            paragraphs: [
              "Verification can check that a cited number agrees with its captured source. It can flag missing support or a mismatch.",
              "It cannot guarantee that a forecast will come true or decide whether a tradeoff fits a priority you never stated. Missing information should remain visible rather than being turned into confidence.",
            ],
            takeaway:
              "A trustworthy answer makes strong claims inspectable and weak assumptions explicit.",
          },
        ],
      },
      {
        number: "06",
        title: "How Vestry Intelligence works",
        description:
          "Follow a request from the first question to a supported answer.",
        slug: "how-vestry-intelligence-works",
        docsHref: "/docs/vestry-intelligence/overview",
        docsTitle: "Vestry Intelligence overview",
        introduction: [
          "We now have the main pieces: context, financial tools, evidence, verification, and controls.",
          "Let’s put them together.",
        ],
        sections: [
          {
            title: "Start with the decision",
            paragraphs: [
              "Imagine asking: “Can I fund a HKD 120,000 plan within twelve months while keeping six months of essential expenses in reserve?”",
              "Vestry first identifies the outcome, time horizon, relevant accounts, constraints, and whether you want analysis or action.",
            ],
          },
          {
            title: "Work through the request",
            bullets: [
              "Assemble the relevant ledger records and durable context.",
              "Choose the financial tools needed to answer the question.",
              "Retrieve current facts and run calculations.",
              "Interpret the results and expose missing assumptions.",
              "Connect important claims to evidence.",
              "Verify the attribution and publish one final answer.",
              "Prepare a proposal only when you ask for a change.",
            ],
            paragraphs: [
              "The exact path changes with the request, but the responsibilities stay consistent.",
            ],
          },
          {
            title: "A good workflow can pause",
            paragraphs: [
              "Vestry may need to ask for the target cost, minimum reserve, or accounts available for funding. It may also need permission before using a capability.",
              "That pause prevents an unstated assumption from becoming a financial mistake.",
            ],
            takeaway:
              "You define the decision and its boundaries. Vestry assembles, calculates, explains, and keeps the work reviewable.",
          },
        ],
      },
    ],
  },
  {
    number: "02",
    title: "Planning with Vestry",
    description:
      "Apply the foundations to one decision, then turn the result into controlled and repeatable work.",
    lessons: [
      {
        number: "07",
        title: "Build useful Memory",
        description:
          "Help Vestry carry personal context forward, follow your preferences, and adapt as your life changes.",
        slug: "build-useful-memory",
        docsHref: "/docs/vestry-intelligence/memory",
        docsTitle: "Memory",
        introduction: [
          "A new financial conversation should not require you to introduce yourself from scratch.",
          "Memory gives Vestry a longer-term understanding of your goals, circumstances, preferences, and constraints. This helps future guidance start from shared context instead of only the question in front of you.",
        ],
        sections: [
          {
            title: "Carry useful context forward",
            paragraphs: [
              "Memory works best for personal context that should remain useful across many decisions.",
              "You might explain, “Money felt unpredictable when I was growing up, so a stable financial foundation matters more to me than reaching a goal as quickly as possible.” Vestry can carry that context forward instead of asking you to restate it whenever a new opportunity appears.",
            ],
          },
          {
            title: "Follow preferences and constraints",
            paragraphs: [
              "Personal context becomes useful when it changes the answer.",
              "If Vestry knows, “I want work to become a choice while my children are still young because being present for them matters more to me than maximizing my income,” it can weigh flexibility and time differently when comparing a higher-paying role, a large purchase, or an investment plan.",
              "The same option may look affordable from the numbers alone. With Memory, Vestry can also recognize whether it fits the life those numbers are meant to support.",
            ],
          },
          {
            title: "Stay current as life changes",
            paragraphs: [
              "Personal context can become stale. A career transition ends, children grow older, responsibilities shift, and a goal that once mattered may become less important.",
              "Open Memory to inspect published topics and their sources, correct outdated content, or forget a topic. Learning from conversations and using Memory in answers have separate settings.",
              "Current balances, transactions, and spending still come from the ledger. Memory carries forward the personal context that helps Vestry interpret those facts.",
            ],
            takeaway:
              "Memory helps Vestry remember what matters to you, apply it when relevant, and revise its understanding as your life changes.",
          },
        ],
      },
      {
        number: "08",
        title: "Frame the decision",
        description:
          "Turn “Can I afford it?” into a question Vestry can investigate.",
        slug: "frame-the-decision",
        docsHref: "/docs/vestry-intelligence/overview",
        docsTitle: "Working with Vestry Intelligence",
        introduction: [
          "“Can I afford this?” hides several decisions.",
          "When is the money needed? Which funds are available? What must remain untouched? Do you want an answer, a proposal, or an ongoing review?",
        ],
        sections: [
          {
            title: "Name five things",
            bullets: [
              "Decision: what are you trying to accomplish?",
              "Horizon: by when, and over which period should Vestry look?",
              "Scope: which accounts, income, spending, and obligations matter?",
              "Constraints: what must remain true?",
              "Action boundary: should Vestry analyze, prepare, or monitor?",
            ],
            paragraphs: [
              "You do not need to name internal tools. Describe what a successful answer must respect.",
            ],
          },
          {
            title: "Make the prompt testable",
            paragraphs: [
              "Instead of “Can I afford a HKD 120,000 plan?”, try: “Assess whether I can fund HKD 120,000 within twelve months from my liquid accounts. Keep six months of essential expenses in reserve, include current obligations, and avoid a projected monthly deficit. Compare a baseline and conservative case. Do not change any records.”",
              "The second request gives Vestry a clear result to investigate and clear boundaries to preserve.",
            ],
          },
          {
            title: "Let missing information become a question",
            paragraphs: [
              "You may not know the final cost or the right reserve. Say what is known and what is provisional.",
              "Vestry can ask you to confirm a value or show how the answer changes across a range. That is better than hiding uncertainty inside one precise number.",
            ],
            takeaway:
              "Define the decision and its boundaries. Let Vestry determine the financial work required.",
          },
        ],
      },
      {
        number: "09",
        title: "Build the one-year plan",
        description:
          "Connect the target to a funding path, reserve, and monthly cash flow.",
        slug: "build-the-one-year-plan",
        docsHref: "/docs/ledger/goals/vestry-intelligence",
        docsTitle: "Goals with Vestry Intelligence",
        introduction: [
          "A plan is not a target divided by twelve.",
          "It also needs a starting point, a funding path, and conditions that must remain safe while you move toward the target.",
        ],
        sections: [
          {
            title: "Establish the baseline",
            paragraphs: [
              "Start with current liquid assets, liabilities, recurring income, essential and discretionary spending, subscriptions, installments, and any existing goals that use the same capacity.",
              "Use comparable periods. A partial month can show recent activity, but it should not quietly become the basis for a twelve-month plan.",
            ],
          },
          {
            title: "Separate the target from the guardrails",
            bullets: [
              "Target: accumulate HKD 120,000 within twelve months.",
              "Liquidity: keep six months of essential expenses in reserve.",
              "Cash flow: avoid a projected monthly deficit.",
              "Commitments: include known subscriptions and installments.",
              "Uncertainty: exclude unconfirmed bonuses from the conservative case.",
            ],
            paragraphs: [
              "The target describes what you want to reach. The guardrails describe what you are not willing to break on the way there.",
            ],
          },
          {
            title: "Choose a funding path",
            paragraphs: [
              "The plan might combine money safely available today with recurring monthly contributions and a confirmed future inflow.",
              "If HKD 24,000 is available above the reserve, the remaining HKD 96,000 requires HKD 8,000 per month. Vestry still needs to test whether that contribution fits your observed cash flow and upcoming obligations.",
            ],
            takeaway:
              "A viable plan reaches the target while keeping its guardrails.",
          },
        ],
      },
      {
        number: "10",
        title: "Compare scenarios",
        description:
          "See which assumptions matter before you commit to one forecast.",
        slug: "compare-scenarios",
        docsHref: "/docs/ledger/budgeting/pace-forecasts-and-risk",
        docsTitle: "Budget pace, forecasts, and risk",
        introduction: [
          "One forecast can hide the assumption doing most of the work.",
          "Scenario comparison shows how the plan changes when income, spending, timing, or cost moves.",
        ],
        sections: [
          {
            title: "Use a small set of scenarios",
            bullets: [
              "Conservative: confirmed income, higher costs, full reserve, and a buffer for irregular spending.",
              "Baseline: typical complete-month cash flow and the best current cost estimate.",
              "Accelerated: a higher contribution or earlier date, with the tighter guardrail made visible.",
            ],
            paragraphs: [
              "Three scenarios are usually enough to expose the important choices without turning the answer into a spreadsheet of minor variations.",
            ],
          },
          {
            title: "Compare the same outputs",
            paragraphs: [
              "Each scenario should show the completion date, monthly contribution, lowest projected reserve, cash-flow headroom, assumptions, and any guardrail breach.",
              "If one case includes installment payments and another forgets them, the comparison is not meaningful.",
            ],
          },
          {
            title: "Treat forecasts as conditional",
            paragraphs: [
              "A forecast describes what may happen if the assumptions hold. It does not promise the future.",
              "If the accelerated plan succeeds only when every month resembles your best recent month, that dependency should be part of the decision.",
            ],
            takeaway:
              "The best scenario is the one whose tradeoffs match the risk you are willing to carry.",
          },
        ],
      },
      {
        number: "11",
        title: "Move from advice to action",
        description:
          "Choose an execution mode and confirm what changed in the saved record.",
        slug: "move-from-advice-to-action",
        docsHref: "/docs/vestry-intelligence/approval-modes",
        docsTitle: "Approval modes",
        introduction: [
          "After comparing the scenarios, you might decide to create a goal or adjust a budget.",
          "That decision moves the work from analysis toward action. Vestry keeps the boundary visible.",
        ],
        sections: [
          {
            title: "Three levels of work",
            bullets: [
              "An answer explains the current state and recommendation.",
              "A proposal prepares a specific financial change for review.",
              "An applied change updates the financial record under the selected execution authority.",
            ],
            paragraphs: [
              "A recommendation does not become true in the ledger just because it appeared in chat.",
            ],
          },
          {
            title: "Permission is not approval",
            paragraphs: [
              "Tool permission allows Vestry to use a capability within a defined scope. Proposal approval decides whether one specific change should happen.",
              "Ask for approval keeps proposal decisions with you. Approve for me automatically processes new proposals while retaining their preview. Unlimited Beta authorizes direct database changes without proposal cards. Tool permission and the resulting saved record remain separate things to inspect.",
            ],
          },
          {
            title: "Check the resulting record",
            paragraphs: [
              "Before authorizing a change, confirm its amount, dates, accounts, categories, guardrails, and side effects. Choose the execution mode before the task when you want to retain proposal review.",
              "After execution, check the ledger or planning workspace that owns the result. In Unlimited, a failed or stopped task can leave earlier committed changes in place. Read those records before retrying.",
            ],
            takeaway:
              "Evidence supports the recommendation. Your selected authority governs execution; the saved record confirms its outcome.",
          },
        ],
      },
      {
        number: "12",
        title: "Automate the review",
        description:
          "Turn a proven review into a bounded, inspectable routine.",
        slug: "automate-the-review-loop",
        docsHref: "/docs/automations",
        docsTitle: "Automations",
        introduction: [
          "A twelve-month plan changes as new income, spending, and obligations arrive.",
          "Once you have a review that works interactively, Vestry can repeat it as an Automation.",
        ],
        sections: [
          {
            title: "Automate a job you understand",
            paragraphs: [
              "Run the review manually first. This shows which records are required, which calculations matter, what the output should contain, and which capabilities the saved Automation should receive. Its capabilities are configured separately from interactive Unlimited access. New financial proposals can still follow the account’s Approve for me preference, so inspect that setting before scheduling writes.",
              "For example: review progress after each completed month, recalculate reserve coverage and cash-flow headroom, and report material deviations without changing any records.",
            ],
          },
          {
            title: "Define the boundary",
            bullets: [
              "Choose a trigger that runs after the required data is ready.",
              "Enable only the capabilities the review needs.",
              "State the expected output and missing-data behavior.",
              "Keep mutation tools out of a read-only monitor.",
              "Test the definition with Run now before relying on the schedule.",
            ],
            paragraphs: [
              "Each run keeps the definition, tools, evidence, output, and errors for that occurrence, so you can inspect what happened later.",
            ],
          },
          {
            title: "Keep judgment with the user",
            paragraphs: [
              "Automation memory can carry concise continuity between runs. It should not replace the ledger or grow into a second transcript.",
              "Inspect the Run, its Attempt, and its separate memory outcome. If required access is missing, work fails repeatedly, or output becomes unstable, pause future runs and revise the definition. Pausing a schedule does not reverse an earlier write.",
            ],
            takeaway: "Automate the review, not your judgment.",
          },
        ],
      },
    ],
  },
  {
    number: "03",
    title: "Working with the current workspace",
    description:
      "Read current account insights, preserve useful analysis, recover partial work, and repeat a complete review.",
    lessons: [
      {
        number: "13",
        title: "Read account history and spending estimates",
        description:
          "Separate a dated balance, historical coverage, and a conditional spending estimate.",
        slug: "read-account-history-and-forecasts",
        docsHref: "/docs/ledger/accounts/account-details",
        docsTitle: "Account details",
        introduction: [
          "An account can have a correct present balance and incomplete earlier history. Its charts should help you see that difference.",
          "Start by choosing the period whose question you want to answer.",
        ],
        sections: [
          {
            title: "Read the period before the headline",
            paragraphs: [
              "Account Overview shows the last available balance inside the selected range and its covered change. A past range can therefore show a past balance rather than today’s balance. Choose dates beside the Overview / Historical Data tabs. Historical Data lists transactions in that range, with the balance after each transaction and pagination for longer histories.",
              "Use the same native currency and business dates when comparing that result with an external statement.",
            ],
          },
          {
            title: "Ask what the forecast estimates",
            paragraphs: [
              "The spending panel compares five earlier months, the current month, and five later months. Its estimate uses the average of covered completed historical months; credit cards use their statement-charge context.",
              "This is an account spending estimate. It does not simulate future balances, new income, or every obligation in the ledger. A Budgeting projection uses a different method and scope.",
            ],
          },
          {
            title: "Investigate missing coverage",
            paragraphs: [
              "An unavailable value is not zero. Check dated opening evidence, covered historical months, and required card-statement records before asking for a repair.",
              "If the history needs a supported correction, inspect its proposal and verify the saved result. Do not add an arbitrary transaction merely to make a chart appear.",
            ],
            takeaway:
              "Know the date, coverage, currency, and method before interpreting the line.",
          },
        ],
      },
      {
        number: "14",
        title: "Keep the analysis you will need again",
        description:
          "Preserve published files, their source context, and the conversation that owns them.",
        slug: "keep-analysis-files-and-context",
        docsHref: "/docs/vestry-intelligence/analysis-files",
        docsTitle: "Analysis files",
        introduction: [
          "A useful review may produce a report or spreadsheet that you want to revisit after the task ends.",
          "Ask for the file and enough context to understand what it represents later.",
        ],
        sections: [
          {
            title: "Specify a useful saved output",
            paragraphs: [
              "Ask for the review period, included accounts, currency, sources, assumptions, missing inputs, and completed actions to accompany the output. A file without that context can be easy to misread later.",
              "Check the final published artifact and open or download it. An unfinished scratch file or a successful command exit alone does not establish a usable published result.",
            ],
          },
          {
            title: "Return through the original conversation",
            paragraphs: [
              "Published artifacts are retained separately from temporary execution workspaces and remain available with the session after scratch cleanup. Files have a different view from web, Memory, and session sources.",
              "Reopening an old report does not refresh its contents against today’s ledger. Ask for a new dated analysis when the underlying records change.",
            ],
          },
          {
            title: "Preserve ownership and copies deliberately",
            paragraphs: [
              "Deleting a session removes its owned artifacts. Download important files before permanent deletion and keep your own source exports when needed.",
              "The supported encrypted backup has a defined scope. It should not be assumed to include every analysis output or every external copy.",
            ],
            takeaway:
              "Retain the conversation and a useful local copy; keep the report’s original scope visible.",
          },
        ],
      },
      {
        number: "15",
        title: "Continue after interrupted work",
        description:
          "Find committed results before retrying a failed answer, proposal, or organization job.",
        slug: "continue-after-interrupted-work",
        docsHref: "/docs/reference/data-and-history",
        docsTitle: "Data and history lifecycles",
        introduction: [
          "A timeout tells you that a request did not finish normally. It does not tell you that every earlier action was undone.",
          "Recovery begins with the owner of the result, not with repeating the whole instruction.",
        ],
        sections: [
          {
            title: "Separate execution from the final answer",
            paragraphs: [
              "A financial change can commit before a later tool step or final-answer verification fails. Read the target account, transaction, plan, or proposal group to establish the current state.",
              "In proposal modes, inspect each item’s outcome. In Unlimited, inspect direct execution results and the saved ledger. Stop does not roll back committed changes.",
            ],
          },
          {
            title: "Check independently saved work",
            paragraphs: [
              "Memory organization can publish a reviewed topic before another topic fails. Compatible checkpoints and cumulative budgets let automatic recovery continue within the existing allowance. When the budget is exhausted, explicitly choosing Continue grants a fresh allowance for unfinished work.",
              "Automation memory and its financial task can also have separate outcomes. The Run and Attempt explain execution; a successful memory update alone does not establish that the financial task succeeded.",
            ],
          },
          {
            title: "Retry the unfinished part",
            paragraphs: [
              "Keep the original session, occurrence, or proposal identity when its workflow supports recovery. Avoid creating a second subscription charge or a second import because the first response was lost.",
              "If you cannot establish what committed, stop the repeated write and inspect the owning workspace or send a support report with the specific error.",
            ],
            takeaway:
              "Read first, identify what remains unfinished, and retry only that work.",
          },
        ],
      },
      {
        number: "16",
        title: "Complete a monthly financial review",
        description:
          "Connect record checks, obligations, plans, and retained evidence in one repeatable routine.",
        slug: "complete-a-monthly-review",
        docsHref: "/docs/getting-started/month-end-review",
        docsTitle: "Review a completed month",
        introduction: [
          "A recurring review is useful when the same steps keep producing an inspectable result.",
          "Choose a completed month and one reporting convention before comparing the workspaces.",
        ],
        sections: [
          {
            title: "Establish facts before conclusions",
            paragraphs: [
              "Confirm imported rows have posted, inspect transactions for the chosen dates, and compare account positions with the external records you have. Keep missing coverage explicit.",
              "Review card statements, recurring charges, installment terms, and attributed payments without counting a transfer as new spending or a repayment as another purchase.",
            ],
          },
          {
            title: "Review plans under their actual definitions",
            paragraphs: [
              "Select the applicable budget month and keep category and tag allocations as parallel views. Spending trend compares full months with spending through the equivalent day; its Average is a mean, while future-month estimates use the median of recent completed months. Review Goal health separately from funding.",
              "Weekly summary reviews the last seven days, and Budget insight assesses the current month using category pressure, cash reserves, and upcoming payments. They keep those scopes when you review an older month. If two displays differ, align their period, currency, record coverage, and method before proposing a correction.",
            ],
          },
          {
            title: "Keep a result that can support the next review",
            paragraphs: [
              "Save a dated summary of confirmed results, assumptions, unresolved records, and actions actually completed. Publish a useful file when needed, and preserve its owning conversation.",
              "Once the procedure works, create an Automation with explicit access and missing-data behavior. Test Run now and inspect the saved outcomes before relying on the schedule.",
            ],
            takeaway:
              "A completed review states both what is established and what remains unresolved.",
          },
        ],
      },
      {
        number: "17",
        title: "Review a credit-card statement",
        description:
          "Match charges and repayments to the right statement before recording a payment.",
        slug: "review-a-credit-card-statement",
        docsHref: "/docs/ledger/accounts/credit-card-statements",
        docsTitle: "Credit-card statements",
        introduction: [
          "Open the credit-card account and expand a statement in Statement activity. Start with its closing date and due date, then compare its records with the bank statement.",
          "The account balance, statement amount, and remaining amount due answer different questions. Keep them separate during the review.",
        ],
        sections: [
          {
            title: "Check which statement owns the payment",
            paragraphs: [
              "Read Charges and Payments & credits together with the statement curve. A payment made after a closing date can settle that closed statement; its posting date alone does not make it a payment toward the next statement.",
              "Compare the payment amount, date, and statement association. A refund is a credit, but it is not another repayment or another purchase.",
            ],
          },
          {
            title: "Record a payment for the current issued statement",
            paragraphs: [
              "Make a payment is available for the current eligible issued statement with an amount remaining. Open the payment overview, then enter the funding account, amount, and date in the payment form. Review the details before recording.",
              "An open cycle is an estimate, not an issued bill. Historical statements remain readable, but paying or handling the current bill does not make an older bill the current payment target. Check the saved payment before retrying after an interruption.",
            ],
          },
          {
            title: "Review carry-forward separately from payment",
            paragraphs: [
              "Turning off carry-forward excludes that issued statement’s balance from subsequent derived statements. It does not pay the old bill or change the posted account balance. Later bank-confirmed statements provide their own balance anchor.",
              "After changing carry-forward, inspect the next derived statement and its curve. Restore the setting to recalculate from the original records when the exclusion is no longer intended.",
            ],
            takeaway:
              "A correct payment belongs to the intended issued statement, even when its date falls inside the next cycle.",
          },
        ],
      },
      {
        number: "18",
        title: "Follow a notification to its evidence",
        description:
          "Use Budget, installment, usage, and Memory details to understand what changed.",
        slug: "review-notification-evidence",
        docsHref: "/docs/account-and-app/notifications",
        docsTitle: "Notifications",
        introduction: [
          "Open Notifications and select an item to read its details. Identify the event’s month, installment period, or Memory revision before comparing it with another screen.",
          "Some details show records saved with the event; others load the current state for the event’s scope.",
        ],
        sections: [
          {
            title: "Read Budget and usage in the correct month",
            paragraphs: [
              "A Budget notification opens details for the affected month and category or tag. It uses the available budget data for that month, so later edits can change the displayed forecast. It is not a frozen copy of the original warning.",
              "A usage notification shows the relevant month’s allowance and usage. Follow the request details when available to inspect the activity behind the total.",
            ],
          },
          {
            title: "Separate the notified installment from its schedule",
            paragraphs: [
              "The installment detail highlights the period that produced the notification. Read its posted principal and fee before reviewing the full schedule. Later payments do not move the notification’s focus to a newer period.",
              "The schedule can reflect later changes. A canceled future period is not a posted payment, and an unavailable plan should not be treated as evidence that a payment never occurred.",
            ],
          },
          {
            title: "Read Memory changes with their original references",
            paragraphs: [
              "Memory details show the topic change and its associated revision. Open the topic title to inspect the topic, or expand the raw diff when you need the full change.",
              "References belong to the historical change. If those references are unavailable, do not substitute today’s topic references as proof of what the older change used.",
            ],
            takeaway:
              "Match the notification’s scope and time before interpreting its details.",
          },
        ],
      },
      {
        number: "19",
        title: "Review a receipt from your mailbox",
        description:
          "Follow a message and attachment into a read-only comparison with the ledger.",
        slug: "review-a-gmail-receipt",
        docsHref: "/docs/vestry-intelligence/gmail",
        docsTitle: "Gmail",
        introduction: [
          "A receipt can tell you what a merchant charged. Your ledger tells you what you have already recorded. Start by bringing those two sources into the same review.",
        ],
        sections: [
          {
            title: "Connect and define the search",
            paragraphs: [
              "Open Plugins → Gmail, complete Google sign-in, and confirm the connected email address. Review the plugin’s enabled tools and approval preferences.",
              "Ask for a specific sender, period, or subject. State that the job is read-only when you only want a comparison. Search snippets help locate messages; ask Vestry to read the relevant messages and continue through additional result pages when needed.",
            ],
          },
          {
            title: "Read the attachment as its own source",
            paragraphs: [
              "Open the message in the sidebar and retrieve the relevant attachment. Check the merchant, date, account currency, and whether the file describes a purchase, refund, or card repayment.",
              "A scanned PDF needs page and table checks. A workbook needs its sheet, cells, and saved formulas examined. A filename alone does not establish the amount or the period.",
            ],
          },
          {
            title: "Compare before creating anything",
            paragraphs: [
              "Ask Vestry to find existing ledger matches and separate confirmed matches, possible duplicates, and missing records. Preserve unresolved differences.",
              "If you authorize a correction, inspect the saved transaction afterward. Email permissions and financial approvals are separate; reading a receipt does not authorize sending mail or posting an expense.",
            ],
            takeaway:
              "Keep the message, attachment, and saved transaction distinct so one purchase is recorded once.",
          },
        ],
      },
      {
        number: "20",
        title: "Build a workbook you can inspect",
        description:
          "Separate inputs, formulas, recalculation, and the published file.",
        slug: "build-an-editable-workbook",
        docsHref: "/docs/vestry-intelligence/spreadsheets",
        docsTitle: "Spreadsheets",
        introduction: [
          "An editable workbook is useful when you want to explore assumptions after the conversation ends. Specify both what it should calculate and how its results should be checked.",
        ],
        sections: [
          {
            title: "Define the model before the formatting",
            paragraphs: [
              "Name the source period, accounts, currency, decision, and required sheets. Ask for actual ledger values, assumptions, and calculated outputs to remain distinguishable.",
              "For a monthly budget, place adjustable income and spending assumptions in input cells and link totals and charts to them. Creating this file does not change the saved Vestry budget.",
            ],
          },
          {
            title: "Check formulas and fresh results",
            paragraphs: [
              "Ask for recalculation after edits and a check of important totals, error cells, and changed assumptions. A formula and its saved cached value are different evidence.",
              "Vestry uses LibreOffice for supported recalculation and print previews. Complex Excel features can differ or fail to survive editing. Keep the original and require an explicit account of unsupported features.",
            ],
          },
          {
            title: "Inspect and keep the deliverable",
            paragraphs: [
              "Open the published PDF preview to review page breaks, charts, clipping, and labels. Download the XLSX to inspect and edit it in a compatible spreadsheet app.",
              "A published artifact is a snapshot of its original inputs. Ask for a fresh dated update when the ledger changes, and download important files before deleting the conversation.",
            ],
            takeaway:
              "A useful workbook makes its inputs editable, its calculations checkable, and its source date clear.",
          },
        ],
      },
      {
        number: "21",
        title: "Turn a bank alert into a checked entry",
        description:
          "Read a message on your Mac, compare it with the ledger, and record a missing purchase.",
        slug: "review-a-messages-bank-alert",
        docsHref: "/docs/vestry-intelligence/messages",
        docsTitle: "Messages on Mac",
        introduction: [
          "A bank alert is useful evidence of a card event. First establish what it describes and whether that event is already in your ledger.",
        ],
        sections: [
          {
            title: "Choose the conversation and period",
            paragraphs: [
              "Open Plugins → Messages and set up macOS access. Choose your reading policy and review the conversation identities in any access request.",
              "Ask for alerts from a named bank or conversation during a specific period. Include a timezone when a midnight boundary matters. Continue through additional pages when you need the whole period.",
            ],
          },
          {
            title: "Match the event to its account",
            paragraphs: [
              "Read the merchant, amount, currency, date, and card reference. Open an attached receipt image when it contains details missing from the message text.",
              "Compare the alert with existing transactions. A purchase, refund, repayment, and temporary authorization can describe different events; resolve an ambiguous alert before recording it.",
            ],
          },
          {
            title: "Review the financial change",
            paragraphs: [
              "For a missing purchase, select the account with @ and ask Vestry to prepare the entry. In Ask for approval, review the proposal card and approve it. In Approve for me, inspect the applied or failed result.",
              "Open Transactions to confirm the saved record. Messages reading permissions and financial approvals are separate. Recording an expense does not require sending a message.",
            ],
            takeaway:
              "Keep the source alert, your approval, and the saved ledger record connected.",
          },
        ],
      },
      {
        number: "22",
        title: "Record an everyday expense",
        description:
          "Give Vestry the amount and account, review the proposal, and confirm the saved result.",
        slug: "record-an-everyday-expense",
        docsHref: "/docs/ledger/transactions/vestry-intelligence",
        docsTitle: "Transactions in Chat",
        introduction: [
          "A short expense request can be enough when its account and context are clear. You can ask for a budget assessment separately when you want one.",
        ],
        sections: [
          {
            title: "Specify the purchase",
            paragraphs: [
              "Choose your approval mode before sending. Type “Dinner 100”, use @ to select the card or account, and include a currency or transaction date when they differ from the intended defaults.",
              "The selected account identifies where the expense belongs. Answer any question about unresolved fields, such as a choice between accounts or categories.",
            ],
          },
          {
            title: "Follow your approval mode",
            paragraphs: [
              "Ask for approval presents a proposal card for review. Check the amount, date, account, currency, and category, make any needed edits, and approve the entry.",
              "Approve for me can apply new valid proposals automatically. The card shows the outcome; changing modes does not approve a proposal that was already waiting. Unlimited allows direct writes without an ordinary proposal card.",
            ],
          },
          {
            title: "Check the saved outcome",
            paragraphs: [
              "Open Transactions and inspect the entry. The saved transaction establishes that the change was applied.",
              "If the connection fails, reopen the same Chat and inspect the proposal and ledger before sending the request again. A stream interruption does not undo an expense already recorded.",
            ],
            takeaway:
              "A clear account mention and a checked saved result keep routine bookkeeping brief.",
          },
        ],
      },
    ],
  },
];

export const learnPageTree: PageTree.Root = {
  type: "root",
  name: "Learn Vestry",
  children: [
    {
      type: "page",
      name: "Course overview",
      url: "/learn",
    },
    ...learnChapters.map(
      (chapter): PageTree.Folder => ({
        type: "folder",
        name: chapter.title,
        collapsible: false,
        children: chapter.lessons.map((lesson) => ({
          type: "page",
          name: lesson.title,
          url: `/learn/${lesson.slug}`,
        })),
      }),
    ),
  ],
};

export const learnLessons = learnChapters.flatMap((chapter) =>
  chapter.lessons.map((lesson) => ({
    ...lesson,
    chapterTitle: chapter.title,
  })),
);

export function findLearnLesson(slug: string | undefined) {
  if (!slug) return undefined;
  return learnLessons.find((lesson) => lesson.slug === slug);
}
