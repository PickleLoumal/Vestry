# Filing evidence record

The skill works with cited observations, not provider-specific Python objects.
For every filing preserve this minimum identity:

- legal issuer name and ticker/CIK when available;
- form type and amendment status;
- accession number or stable filing URL;
- filing date and covered reporting period;
- primary source URL and access date.

For every extracted observation also preserve:

- statement or filing section and line label;
- value, unit, currency, scale, and sign convention;
- instant date or duration start/end;
- reported versus management-defined non-GAAP status;
- comparative period and any restatement or taxonomy mismatch.

Pass only current-turn `{name, selection, evidence_ref}` inputs for observations, choosing `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result, required by the requested
calculation to `analysis_exec`. `$VESTRY_DATA_DIR` exposes the typed
value. Use `$VESTRY_RESULTS_PATH` for derived outputs; the runtime binds the complete
complete inherited data manifest and execution receipt explicitly.
