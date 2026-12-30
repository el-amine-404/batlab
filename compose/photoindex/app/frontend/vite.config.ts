import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  // `npm run dev` against a running photoindex (PHOTOINDEX_API=http://host:8080).
  server: { proxy: { "/api": process.env.PHOTOINDEX_API ?? "http://localhost:8080" } },
  worker: { format: "es" },
  build: {
    outDir: "dist",
    // Source maps beside the files: fetched only by a browser's developer tools (the code is public anyway),
    // so errors there name the real file and line. MAPS=0 leaves them out.
    sourcemap: process.env.MAPS !== "0",
    chunkSizeWarningLimit: 1600,
    rollupOptions: {
      output: {
        manualChunks: (id: string) =>
          /node_modules\/echarts|node_modules\/zrender/.test(id) ? "charts"
            : /node_modules\/(react|react-dom|scheduler)\//.test(id) ? "vendor" : undefined,
      },
    },
  },
});
