import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  base: "@@BASE@@",
  plugins: [react()],
  build: { assetsInlineLimit: @@INLINE@@ },
  server: { proxy: { "/api": "http://localhost:@@PORT@@" } },
});
