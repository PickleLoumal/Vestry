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
              "Vestry connects a reasoning model to your ledger, specialized financial tools, DREAM, selected memories, evidence, and approval boundaries.",
              "The ledger establishes current financial facts. DREAM gives Vestry durable direction. Memory carries useful personal context, such as a preference for conservative assumptions or a responsibility that should shape future recommendations.",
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
              "The model still does the reasoning. The harness gives it reliable ways to observe, calculate, and prepare work.",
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
              "Imagine laying everything for a decision on one desk. Your ledger contains current financial records. The conversation contains the question you are working through. DREAM explains longer-term direction. Memory carries selected preferences. Skills provide methods. Files and web sources add material for this particular task.",
              "Vestry can work across the whole desk without pretending every document is the same kind of truth.",
            ],
          },
          {
            title: "Use each source for its job",
            bullets: [
              "Use the ledger for current balances, transactions, budgets, goals, and obligations.",
              "Use the conversation for the current request and temporary assumptions.",
              "Use DREAM for durable direction and constraints.",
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
              "For a major plan, Vestry might combine current liquidity and cash flow from the ledger with a reserve preference from DREAM and a target date from the conversation.",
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
              "External prices or guidance should retain their publisher and date.",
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
        title: "Start with DREAM",
        description:
          "Help Vestry carry personal context forward, follow your preferences, and adapt as your life changes.",
        slug: "start-with-dream",
        docsHref: "/docs/vestry-intelligence/dream",
        docsTitle: "DREAM",
        introduction: [
          "A new financial conversation should not require you to introduce yourself from scratch.",
          "DREAM gives Vestry a longer-term understanding of your goals, circumstances, preferences, and constraints. This helps future guidance start from shared context instead of only the question in front of you.",
        ],
        sections: [
          {
            title: "Carry useful context forward",
            paragraphs: [
              "DREAM works best for personal context that should remain useful across many decisions.",
              "You might explain, “Money felt unpredictable when I was growing up, so a stable financial foundation matters more to me than reaching a goal as quickly as possible.” Vestry can carry that context forward instead of asking you to restate it whenever a new opportunity appears.",
            ],
          },
          {
            title: "Follow preferences and constraints",
            paragraphs: [
              "Personal context becomes useful when it changes the answer.",
              "If Vestry knows, “I want work to become a choice while my children are still young because being present for them matters more to me than maximizing my income,” it can weigh flexibility and time differently when comparing a higher-paying role, a large purchase, or an investment plan.",
              "The same option may look affordable from the numbers alone. With DREAM, Vestry can also recognize whether it fits the life those numbers are meant to support.",
            ],
          },
          {
            title: "Stay current as life changes",
            paragraphs: [
              "Personal context can become stale. A career transition ends, children grow older, responsibilities shift, and a goal that once mattered may become less important.",
              "DREAM is revisioned so Vestry can update that understanding over time instead of accumulating conflicting versions of you.",
              "Current balances, transactions, and spending still come from the ledger. DREAM carries forward the personal context that helps Vestry interpret those facts.",
            ],
            takeaway:
              "DREAM helps Vestry remember what matters to you, apply it when relevant, and revise its understanding as your life changes.",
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
          "Keep the answer, the prepared change, and your approval separate.",
        slug: "move-from-advice-to-action",
        docsHref: "/docs/getting-started/concepts",
        docsTitle: "Proposals and approvals",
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
              "An applied change updates the financial record after approval.",
            ],
            paragraphs: [
              "A recommendation does not become true in the ledger just because it appeared in chat.",
            ],
          },
          {
            title: "Permission is not approval",
            paragraphs: [
              "Tool permission allows Vestry to use a capability within a defined scope. Proposal approval decides whether one specific change should happen.",
              "Keeping these decisions separate prevents a useful analysis from silently becoming a financial mutation.",
            ],
          },
          {
            title: "Check the resulting record",
            paragraphs: [
              "Before approval, confirm the amount, dates, accounts, categories, guardrails, and side effects.",
              "After approval, check the ledger or planning workspace that owns the result. The applied record, not the earlier conversation, confirms what changed.",
            ],
            takeaway:
              "Evidence supports the recommendation. Your approval authorizes the change.",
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
              "Run the review manually first. This shows which records are required, which calculations matter, what the output should contain, and where approval must remain with you.",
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
              "If a run needs approval, fails repeatedly, or starts producing unstable output, pause it and fix the definition.",
            ],
            takeaway: "Automate the review, not your judgment.",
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
