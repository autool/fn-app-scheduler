import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  base: "/app/fn-app-scheduler/",
  plugins: [vue()],
  build: {
    outDir: "../fn-app-scheduler/app/web",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    cssCodeSplit: false,
    license: { fileName: "third-party-licenses.md" },
    rollupOptions: {
      output: {
        inlineDynamicImports: true,
        entryFileNames: "app.js",
        assetFileNames: (asset) => asset.names.some((name) => name.endsWith(".css")) ? "style.css" : "brand[extname]"
      }
    }
  }
});
