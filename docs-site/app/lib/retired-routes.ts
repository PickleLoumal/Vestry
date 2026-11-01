const csvGuides = new Set([
  "ledger/csv-imports",
  "ledger/csv-imports/prepare-and-upload",
  "ledger/csv-imports/map-columns",
  "ledger/csv-imports/accounts-and-categories",
  "ledger/csv-imports/review-workspace",
  "ledger/csv-imports/intelligence-resolve",
  "ledger/csv-imports/import-and-recover",
]);

export function retiredDocsDestination(slug: string): string | undefined {
  const path = slug.replace(/\/+$/, "");
  if (path === "models-and-usage/provider-keys")
    return "/docs/models-and-usage/ai-access";
  if (csvGuides.has(path)) return "/docs/vestry-intelligence/statement-review";
  if (path === "vestry-intelligence/dream")
    return "/docs/vestry-intelligence/memory";
  if (path === "vestry-intelligence/financial-missions")
    return "/docs/vestry-intelligence/overview";
  return undefined;
}

export function retiredLearnDestination(slug: string): string | undefined {
  return slug.replace(/\/+$/, "") === "start-with-dream"
    ? "/learn/build-useful-memory"
    : undefined;
}
