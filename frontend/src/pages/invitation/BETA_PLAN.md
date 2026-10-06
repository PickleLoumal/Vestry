# Private beta programme — first draft

Preview: `http://127.0.0.1:5181/invitation.html` using the invitation Vite config.
The programme is rendered by `BetaPlan.tsx` directly after the invitation, as
sheets 02 and 03. There is one HTML entry and no separate programme page.

## Agreed programme

- Five individual participants; 7 October–2 December 2026 (eight weeks).
- Four individual Zoom conversations, 30 minutes each: 21 October,
  4 November, 18 November and 2 December. All are Wednesdays.
- Exact appointment times are arranged individually; dates are checkpoints.
- Founder covers software and AI usage, providing Voyage, DeepSeek, Qwen,
  JEV and GLM. No quantitative or unlimited-usage promise is added.
- Primary research objective: sustained usefulness. Also investigate usability,
  reliability and willingness to pay.
- Product onboarding already exists. The programme begins with everyday use.

## Participant pages

1. Left-aligned running header and fine horizontal rule matching the schedule
   sheet, followed by the calendar, introduction, duration, format, feedback and cost arrangements,
   with no repeated signoff.
2. A contents-page-style schedule with generous upper whitespace, four rows,
   week numbers at the far left, dates and duration in the middle, and
   descriptions on the right. Fine horizontal rules
   separate the entries. On narrow screens the descriptions sit below
   the date. Layout reference: the user's supplied contents
   page screenshot (28 September 2026, 13:29).

The calendar shows ISO week numbers in its left column. Interview weeks carry the pencil highlight; their week-number links navigate to and focus the corresponding conversation. A week spanning two months appears in both calendars.
Browser Print / PDF uses three A4 sheets including the preceding invitation. Print
pagination and rendered desktop/mobile acceptance remain subject to visual QA.

Typography, paper texture, signature and brand colours are taken from the current
invitation implementation and README. No dependency or external font is added.

## Research basis and wording provenance

The four themes and participant descriptions are the first-draft editorial
adaptation requested in this round. They are not verbatim source questions or
a published four-session protocol. The invitation retains the founder signatures; the programme does not repeat them. Dates, duration and cost wording reflect the
user's decisions. This participant document does not substitute for the full
moderator guide; the earlier sparse question list is not a complete interview.

| Checkpoint | Research focus | Source relationship |
| --- | --- | --- |
| 21 October — Everyday use | Actual experiences, outcomes and friction | Monzo observes specific user behaviour and records findings against an analysis matrix. |
| 4 November — Habits & routines | Repeated use and financial context | Monzo's 30-day diary study spans initial reactions and payday; Escalent's joint-account beta combines weekly remote diaries and interviews. |
| 18 November — Confidence & trust | Checking AI results, accuracy and breakdowns | Sopra Steria combines banking-use observation and interviews on banking and AI. Its published sessions are 75 minutes, not this programme's 30 minutes. |
| 2 December — Value & next steps | Benefits, remaining needs and subscription considerations | YNAB's 2021 recruitment targets people who tried but did not subscribe, with 30-minute interviews; Superhuman publishes its product-value survey. |

Sources:

- [Monzo: evaluative research, 45-minute sessions and 15-minute analysis gaps](https://monzo.com/blog/2019/02/11/user-research-analysis)
- [Monzo: 30-day diary study](https://monzo.com/blog/how-we-measured-change-aversion-with-our-new-home-screen)
- [Escalent: joint-account fintech beta](https://escalent.co/success-stories/ux-research-case-study-how-user-experience-research-built-a-better-fintech-product/)
- [Sopra Steria: AI-first banking research](https://www.soprasteria.com/insights/details/ai-first-user-research-and-perspectives-in-france)
- [YNAB: 30-minute non-subscriber research recruitment](https://www.reddit.com/r/ynab/comments/q3wgg4/)
- [Superhuman: product-market-fit survey](https://review.firstround.com/how-superhuman-built-an-engine-to-find-product-market-fit/)

For the moderator schedule, allow 15 minutes after each call to record findings,
following Monzo's analysis-gap practice. With this programme's 30-minute calls,
that is 3 hours 45 minutes per five-person round, 15 hours across four rounds,
before preparation and follow-up work. Session-by-session verbatim question
sourcing and full interview scripts remain a separate work item.

## First-draft checks

- JavaScript syntax, local asset paths and preview HTTP requests passed.
- DOM checks confirmed three calendars, four Wednesday checkpoints, the
  56-day programme duration, date placement and link/focus navigation.
- Browser rendering, responsive geometry and PDF pagination have not been
  visually inspected. The local preview is available for review.
