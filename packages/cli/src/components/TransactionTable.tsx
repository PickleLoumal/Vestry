export interface QueryTransaction {
  id: string;
  date: string;
  type: string;
  amount: number;
  description: string;
  source_account?: string;
  destination_account?: string;
  category?: string;
}

export function renderTransactionRows(transactions: QueryTransaction[]): string[] {
  const lines: string[] = [];
  lines.push("DATE         TYPE      AMOUNT        DESCRIPTION");
  lines.push("--------------------------------------------------------------");
  for (const tx of transactions) {
    const date = (tx.date ?? "").slice(0, 10).padEnd(12);
    const type = String(tx.type ?? "").slice(0, 8).toUpperCase().padEnd(10);
    const amount = Number(tx.amount ?? 0).toFixed(2).padStart(10);
    const description = String(tx.description ?? "").slice(0, 44);
    lines.push(`${date}${type}${amount}  ${description}`);
  }
  return lines;
}
