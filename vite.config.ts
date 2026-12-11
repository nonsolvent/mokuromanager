import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

export default defineConfig({
  plugins: [svelte()],
  clearScreen: false,
  server: { port: 1420, strictPort: true, watch: { ignored: ["**/mokurovenv/**", "**/create/**", "**/manga/**", "**/temp/**", "**/src-tauri/**", "**/backend/**", "**/packaging/**", "**/release/**"] } },
  build: { target: "safari15", outDir: "dist", emptyOutDir: true },
});
