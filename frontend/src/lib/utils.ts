import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function formatCurrency(num: number, currency = 'HKD'): string {
  return new Intl.NumberFormat('en-HK', { 
    style: 'currency', 
    currency: currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 0 
  }).format(num)
}

export function parseBeancountAmount(str: string): { amount: number; currency: string } {
  if (!str) return { amount: 0, currency: 'HKD' }
  
  // Match numbers with optional commas, decimals, and negative sign
  // Examples: "90,000.00 HKD", "-1,234.56 USD", "1234 CNY"
  const match = str.match(/([-]?[\d,]+\.?\d*)\s+([A-Z]{3})/)
  if (match) {
    // Remove commas before parsing
    const numStr = match[1].replace(/,/g, '')
    return { amount: parseFloat(numStr), currency: match[2] }
  }

  // Fallback: try to extract any number
  const numMatch = str.match(/([-]?[\d,]+\.?\d*)/)
  if (numMatch) {
    const numStr = numMatch[1].replace(/,/g, '')
    return { amount: parseFloat(numStr), currency: 'HKD' }
  }

  return { amount: 0, currency: 'HKD' }
}

export function delay(ms: number): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, ms))
}

