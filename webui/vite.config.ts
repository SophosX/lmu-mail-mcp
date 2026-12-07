import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { "/api": process.env.STUDI_API || "http://127.0.0.1:8095" } },
  build: { sourcemap: false, chunkSizeWarningLimit: 800 },
});
