import { defineConfig } from "vite";
export default defineConfig({
  server: {
    proxy: {
      // Keep the browser's Host: the API rejects writes whose Origin differs from Host,
      // and Vite's string shorthand would rewrite Host to the proxy target.
      "/api": {
        target: process.env.API_PROXY_TARGET || "http://127.0.0.1:8080",
        changeOrigin: false,
      },
    },
  },
});
