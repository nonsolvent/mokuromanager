import { defineConfig, type Plugin } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// Dev only: WebKit must store nothing from the dev server. From its disk cache it requested a component's
// styles before the component itself on the next start, which Vite can't answer then ("failed to load virtual
// css module"): the app opened unstyled. Vite marks modules no-cache itself, so its header is replaced.
const noStore: Plugin = {
  name: "no-store",
  configureServer(server) {
    server.middlewares.use((_req, res, next) => {
      const set = res.setHeader.bind(res);
      res.setHeader = (name, value) => set(name, name.toLowerCase() === "cache-control" ? "no-store" : value);
      res.setHeader("Cache-Control", "no-store");
      next();
    });
  },
};

export default defineConfig({
  plugins: [svelte(), noStore],
  clearScreen: false,
  server: { port: 1420, strictPort: true, watch: { ignored: ["**/mokurovenv/**", "**/create/**", "**/manga/**", "**/temp/**", "**/src-tauri/**", "**/backend/**", "**/packaging/**", "**/release/**"] } },
  build: { target: "safari15", outDir: "dist", emptyOutDir: true },
});
