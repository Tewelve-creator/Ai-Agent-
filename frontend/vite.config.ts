import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import basicSsl from "@vitejs/plugin-basic-ssl";

// 本项目未安装 @types/node，这里声明构建期仅用到的 Node 全局
declare const process: { cwd(): string };

// 同学联调：发起方启动后端后，加入方在 frontend 目录：
//   set VITE_API_PROXY_TARGET=http://发起方局域网IP:8000
//   npm run dev
// 也可直接用浏览器打开发起方的 Network 地址（走发起方 Vite 代理）。
// 局域网开会必须 HTTPS，否则 getUserMedia 不可用（非 localhost 的 http）。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const apiTarget = (env.VITE_API_PROXY_TARGET || "http://127.0.0.1:8000").replace(/\/$/, "");

  return {
    plugins: [react(), tailwindcss(), basicSsl()],
    server: {
      https: {},
      host: true,
      port: 5173,
      strictPort: false,
      proxy: {
        "/api": {
          target: apiTarget,
          changeOrigin: true,
          ws: true,
          timeout: 300_000,
          proxyTimeout: 300_000,
          // 防止后端 307 Location 写成绝对地址，浏览器跨源跟随后丢鉴权头
          configure: (proxy: any) => {
            // 浏览器 AbortController 取消 SSE 时，立即断开上游，避免后端继续生图/推理
            proxy.on("proxyReq", (proxyReq: any, req: any) => {
              req.on("close", () => {
                if (!req.complete) {
                  try {
                    proxyReq.destroy();
                  } catch {
                    /* ignore */
                  }
                }
              });
            });
            proxy.on("proxyRes", (proxyRes: any) => {
              const loc = proxyRes.headers["location"];
              if (typeof loc !== "string") return;
              try {
                const t = new URL(apiTarget);
                const hostRe = t.port
                  ? new RegExp(`^https?://${t.hostname.replace(/\./g, "\\.")}:${t.port}`, "i")
                  : new RegExp(`^https?://${t.hostname.replace(/\./g, "\\.")}`, "i");
                proxyRes.headers["location"] = loc.replace(hostRe, "");
              } catch {
                proxyRes.headers["location"] = loc.replace(
                  /^https?:\/\/(127\.0\.0\.1|localhost):8000/i,
                  ""
                );
              }
            });
          }
        }
      }
    }
  };
});
