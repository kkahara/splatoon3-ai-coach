import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const proxyTarget = env.VITE_DEV_API_PROXY || "http://127.0.0.1:8770";
  return {
    plugins: [react()],
    server: {
      proxy: {
        "/api": proxyTarget,
      },
    },
  };
});
