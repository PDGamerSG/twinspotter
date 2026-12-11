import { resolve } from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

const API = process.env.TWINSPOTTER_API ?? "http://127.0.0.1:8787"

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": resolve(import.meta.dirname, "./src"),
    },
  },
  server: {
    port: 5273,
    strictPort: true,
    proxy: { "/v1": API },
  },
  preview: {
    port: 5273,
    strictPort: true,
    proxy: { "/v1": API },
  },
})
