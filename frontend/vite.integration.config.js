import { defineConfig, mergeConfig } from "vite";
import baseConfig from "./vite.config";

const config = mergeConfig(
  baseConfig({ mode: "test" }),
  defineConfig({
    test: {
      include: ["integration/**/*.test.jsx"],
      testTimeout: 30000,
      env: { VITE_API_BASE_URL: "http://127.0.0.1:8001" },
    },
  }),
);
config.test.include = ["integration/**/*.test.jsx"];
export default config;
