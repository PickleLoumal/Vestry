import React from "react";
import { Box, Text } from "ink";

import { theme } from "../theme";

interface StatusBarProps {
  ledgerName: string;
  currency: string;
  connected: boolean;
  version: string;
}

export function StatusBar({ ledgerName, currency, connected, version }: StatusBarProps): React.JSX.Element {
  const today = new Date().toISOString().slice(0, 10);
  const right = `${version} | ${connected ? "ONLINE" : "OFFLINE"}`;
  return (
    <Box justifyContent="space-between" borderStyle="single" borderColor={theme.panel} paddingX={1}>
      <Text>{theme.primary(`LEDGER ${ledgerName} [${currency}]`)}</Text>
      <Text>{theme.muted(today)}</Text>
      <Text>{connected ? theme.muted(right) : theme.error(right)}</Text>
    </Box>
  );
}
