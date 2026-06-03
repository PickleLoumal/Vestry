import { Config } from "@remotion/cli/config";
import path from "node:path";
import webpack from "webpack";

Config.setVideoImageFormat("jpeg");
Config.setOverwriteOutput(true);

const remotionRoot = process.cwd();
const repoRoot = path.resolve(remotionRoot, "../..");
const frontendRoot = path.join(repoRoot, "frontend");

Config.overrideWebpackConfig((currentConfiguration) => {
  const rules = currentConfiguration.module?.rules ?? [];
  const nextRules = rules.map((rule) => {
    if (
      typeof rule === "object" &&
      rule !== null &&
      "test" in rule &&
      String(rule.test) === String(/\.css$/i)
    ) {
      return {
        ...rule,
        use: [
          require.resolve("style-loader"),
          require.resolve("css-loader"),
          {
            loader: require.resolve("postcss-loader"),
            options: {
              postcssOptions: {
                config: false,
                plugins: [require("@tailwindcss/postcss")],
              },
            },
          },
        ],
      };
    }
    return rule;
  });

  return {
    ...currentConfiguration,
    resolve: {
      ...currentConfiguration.resolve,
      alias: {
        ...currentConfiguration.resolve?.alias,
        "@/components/transactions/api$": path.join(remotionRoot, "src/vestry-ui-stubs/transactionApi.ts"),
        "@/shared/api$": path.join(remotionRoot, "src/vestry-ui-stubs/sharedApi.ts"),
        "@/components/transactions/useTransactionBusinessTags$": path.join(
          remotionRoot,
          "src/vestry-ui-stubs/businessTags.ts"
        ),
        "@": path.join(frontendRoot, "src"),
      },
      modules: [
        path.join(frontendRoot, "node_modules"),
        path.join(remotionRoot, "node_modules"),
        "node_modules",
      ],
    },
    module: {
      ...currentConfiguration.module,
      rules: nextRules,
    },
    plugins: [
      ...(currentConfiguration.plugins ?? []),
      new webpack.DefinePlugin({
        "import.meta.env": JSON.stringify({
          DEV: true,
          MODE: "development",
          PROD: false,
          VITE_SUPABASE_URL: "",
          VITE_SUPABASE_ANON_KEY: "",
          VITE_SUPABASE_PUBLISHABLE_KEY: "",
        }),
      }),
    ],
  };
});
