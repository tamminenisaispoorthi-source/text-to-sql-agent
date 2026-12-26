import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The API runs on :8080. In development, Vite serves the UI on :5173 and
// forwards API calls to it, so the browser sees one origin (no CORS needed).
const API = "http://localhost:8080";

export default defineConfig({
  plugins: [react()],
  // FastAPI serves the built files under /static (index.html itself at /).
  base: "/static/",
  build: {
    outDir: "../api/app/static",
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: {
      "/v1": API,
      "/ready": API,
      "/health": API,
    },
  },
});
