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

Bind the selected filing fields by source reference in `vql_query` and keep their accession and period with each metric.