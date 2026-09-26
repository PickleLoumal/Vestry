# Coverage-universe discovery

Do not use a static company seed list as authoritative coverage. Build the
universe for the user's requested sector and period from current cited sources.

1. Start with companies explicitly named by the user.
2. Use `web_search` to identify recent sector financing announcements and
   relevant legal entity names.
3. Verify each event with the issuer, investor, regulator, or another primary
   announcement.
4. Keep operating company, parent, subsidiary, fund, and brand identities
   separate.
5. Record unresolved entities and incomplete coverage instead of silently
   dropping them.
6. Deduplicate an event by company, event type, announcement date, and primary
   source; announcement and close dates remain separate fields.

Search results establish candidates, not facts. Disclosed amount, valuation,
stage, investors, and terms require their own cited source. Never infer a
valuation or round stage from the company's sector or maturity.
