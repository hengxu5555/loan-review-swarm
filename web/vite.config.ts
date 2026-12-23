import { readFile, readdir } from "node:fs/promises";
import { dirname, join } from "node:path";
import { createRequire } from "node:module";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// PDF.js needs the package's CMaps for Chinese CID fonts. Serve those data assets
// locally in development, and emit the same paths into the production build.
function pdfAssets(): Plugin {
  const require = createRequire(import.meta.url);
  const root = dirname(require.resolve("pdfjs-dist/package.json"));
  const groups = ["cmaps", "standard_fonts"];
  return {
    name: "local-pdf-assets",
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        const match =
          /^\/pdfjs\/(cmaps|standard_fonts)\/([A-Za-z0-9_.-]+)$/.exec(
            (req.url ?? "").split("?")[0],
          );
        if (!match) return next();
        try {
          const body = await readFile(join(root, match[1], match[2]));
          res.setHeader("Content-Type", "application/octet-stream");
          res.setHeader("Cache-Control", "public, max-age=86400");
          res.end(body);
        } catch {
          res.statusCode = 404;
          res.end("PDF asset not found");
        }
      });
    },
    async generateBundle() {
      for (const group of groups) {
        for (const name of await readdir(join(root, group))) {
          this.emitFile({
            type: "asset",
            fileName: `pdfjs/${group}/${name}`,
            source: await readFile(join(root, group, name)),
          });
        }
      }
    },
  };
}
export default defineConfig({
  plugins: [react(), tailwindcss(), pdfAssets()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
});
