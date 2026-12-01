import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const SEED = fileURLToPath(new URL("../demo/seed.json", import.meta.url));

/** In snapshot mode the app reads the committed demo seed (docs/designs/replay-ui.md §4):
 *  copied into the build as `seed.json`, and served at the same path by `npm run dev`. */
function seed(): Plugin {
  return {
    name: "afr-seed",
    configureServer(server) {
      server.middlewares.use("/seed.json", (_request, response) => {
        response.setHeader("Content-Type", "application/json");
        response.end(readFileSync(SEED));
      });
    },
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "seed.json", source: readFileSync(SEED) });
    },
  };
}

export default defineConfig(() => {
  const snapshot = process.env.VITE_DATA === "snapshot";
  return {
    plugins: [react(), ...(snapshot ? [seed()] : [])],
    server: {
      // the API's loopback check reads the Host header: keep the browser's, so no CORS
      proxy: { "/v1": { target: "http://127.0.0.1:4318", changeOrigin: false } },
    },
  };
});
