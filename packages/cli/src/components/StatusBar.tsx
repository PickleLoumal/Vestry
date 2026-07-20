import React from "react";
import { Box, Text } from "ink";

import { theme } from "../theme";

interface StatusBarProps {
  ledgerName: string;
  currency: string;
  connected: boolean;
  version: string;
  dateKey: string;
}

export function StatusBar({ ledgerName, currency, connected, version, dateKey }: StatusBarProps): React.JSX.Element {
  const right = `${version} | ${connected ? "ONLINE" : "OFFLINE"}`;
  return (
    <Box justifyContent="space-between" borderStyle="single" borderColor={theme.panel} paddingX={1}>
      <Text>{theme.primary(`LEDGER ${ledgerName} [${currency}]`)}</Text>
      <Text>{theme.muted(dateKey)}</Text>
      <Text>{connected ? theme.muted(right) : theme.error(right)}</Text>
    </Box>
  );
}
