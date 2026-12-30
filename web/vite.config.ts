import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // 开发时把接口请求转发给 FastAPI；生产构建由 FastAPI 直接托管 dist
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
