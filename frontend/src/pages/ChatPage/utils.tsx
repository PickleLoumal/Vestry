// Utility functions for ChatPage

import React from 'react';
import { RUNWAY_INFINITE } from './constants';

export const formatRunway = (val: number | string | null | undefined): string => {
  if (val === 'inf' || val === 'Infinity' || val === Infinity) return '∞';
  if (val === null || val === undefined) return '—';
  if (typeof val === 'number') {
    if (val === RUNWAY_INFINITE || val >= 999) return '∞';
    if (val > 100) return '100+';
    return val.toFixed(1);
  }
  return String(val);
};

export const formatTextWithHighlights = (text: string) => {
  const regex = /((?:HK\$|USD\$|¥|CNY|€|£)[0-9,.]+(?:k|K)?|[0-9,.]+(?:%|mo|months?|k|K)|[0-9]+(?:\.[0-9]+)?)/g;
  const parts = text.split(regex);
  return parts.map((part, i) => {
    if (regex.test(part) && part.length > 1 && !part.startsWith('0')) {
      return <span key={i} className="font-bold underline decoration-black/20 underline-offset-4 decoration-1">{part}</span>;
    }
    return part;
  });
};

export const getTimeCode = () => new Date().toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });

export const FinancialValue = ({ 
  value, 
  className = "",
  currency = "HK$ ",
  showCurrency = true
}: { 
  value: number | null | undefined, 
  className?: string,
  currency?: string,
  showCurrency?: boolean
}) => {
  if (value === null || value === undefined) return <span className={className}>— —</span>;
  
  const isNegative = value < 0;
  const absValue = Math.abs(value);
  const formatted = Math.floor(absValue).toLocaleString(undefined, { 
    minimumFractionDigits: 0, 
    maximumFractionDigits: 0 
  });
  
  // Swiss typography: currency symbol muted, number emphasized
  return (
    <span className={`${className} tabular-nums`}>
      {isNegative && '-'}
      {showCurrency && <span className="text-zinc-400 font-normal">{currency}</span>}
      {formatted}
    </span>
  );
};

