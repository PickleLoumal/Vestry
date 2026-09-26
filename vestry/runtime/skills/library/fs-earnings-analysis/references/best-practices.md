# Earnings analysis quality checklist

## Event integrity

- [ ] All documents cover the same company, fiscal period, and event.
- [ ] Expectations used for beat/miss were published before the event.
- [ ] Reported and adjusted definitions are not mixed.
- [ ] Quotes are short, verbatim, dated, and attributed.

## Calculation integrity

- [ ] Current-turn inputs declare `name`, `selection`, and `evidence_ref`.
- [ ] Code reads selected JSON from `$VESTRY_DATA_DIR`.
- [ ] Growth, differences, margins, bridges, and sensitivities run in
      `analysis_exec`.
- [ ] Emitted values retain unit, currency, precision, rounding, period, and
      comparison scope.
- [ ] Price comparisons use aligned canonical dates and adjustment basis.

## Analysis integrity

- [ ] Reported fact, management claim, external expectation, assumption, and
      analyst synthesis are visibly distinct.
- [ ] Missing consensus, transcript, KPI, or peer data remains unavailable.
- [ ] The revised thesis identifies disconfirming evidence.
- [ ] Valuation ranges expose the assumptions that drive them.
- [ ] Every material factual claim has a dated source in the evidence appendix.

Do not claim a private provider, shell workflow, external document runtime, or
unsupported file format.
