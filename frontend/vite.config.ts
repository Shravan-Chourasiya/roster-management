import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The Django API runs on :8000; the dev server proxies /api so the browser keeps
// a single origin (session cookie + CSRF token work without CORS).
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
