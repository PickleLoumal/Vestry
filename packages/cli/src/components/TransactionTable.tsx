export interface QueryTransaction {
  id: string;
  date: string;
  type: string;
  amount: number;
  currency: string;
  description: string;
  source_account?: string;
  destination_account?: string;
  category?: string;
}

const formatAmount = (amount: number, currency: string): string =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    currencyDisplay: "code",
  }).format(amount);

export function renderTransactionRows(transactions: QueryTransaction[]): string[] {
  const lines: string[] = [];
  lines.push("DATE         TYPE      AMOUNT              DESCRIPTION");
  lines.push("--------------------------------------------------------------------");
  for (const tx of transactions) {
    const date = (tx.date ?? "").slice(0, 10).padEnd(12);
    const type = String(tx.type ?? "").slice(0, 8).toUpperCase().padEnd(10);
    const amount = formatAmount(Number(tx.amount ?? 0), tx.currency).padStart(18);
    const description = String(tx.description ?? "").slice(0, 44);
    lines.push(`${date}${type}${amount}  ${description}`);
  }
  return lines;
}

export { formatAmount };
