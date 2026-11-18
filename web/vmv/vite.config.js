import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api/marker-diagnosis": "http://127.0.0.1:8777",
      "/marker-diagnosis-frames": "http://127.0.0.1:8777",
      "/api": "http://127.0.0.1:8765",
    },
  },
});
