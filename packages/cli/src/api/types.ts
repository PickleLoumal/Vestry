export interface TransactionParseResult {
  type: "expense" | "income" | "transfer";
  amount: number;
  description: string;
  date: string;
  source_account_id?: string | null;
  category_name?: string | null;
  confidence?: number;
}

export interface StreamChunk {
  type?: string;
  [key: string]: unknown;
}
