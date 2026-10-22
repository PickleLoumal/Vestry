# Business-code updates retired

Vestry now ships one signed application version containing the shell, frontend,
Python services and compatible migrations. Runtime code is loaded only from the
installed bundle. The separate TUF business loader and publisher are retired.

See [desktop updates](../docs/architecture/desktop-updates.md) for lifecycle,
release migration and validation. Historical changelog entries remain historical.

Do not delete remote legacy feeds, rotate their roots, or delete an old user's
active cache as part of a source-code cleanup. Existing clients still receive the
migration app through version-tag manifests. Before publication,
`check-retired-business-releases.mjs` verifies that published business source
commits are ancestors of the full release. Missing source history fails closed.

New applications do not execute legacy cached code. Cached archives are retained
for diagnosis/recovery; no automatic user-data deletion is part of the migration.
