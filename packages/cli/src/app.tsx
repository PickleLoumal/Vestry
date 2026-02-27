import React from "react";

import type { ApiClient } from "./api/client";
import { VestryInkApp } from "./interactive/app";

interface AppProps {
  api: ApiClient;
  initialCommand?: string;
}

export function App(props: AppProps): React.JSX.Element {
  return <VestryInkApp {...props} />;
}
