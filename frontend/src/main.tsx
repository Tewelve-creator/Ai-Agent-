import React from "react";
import ReactDOM from "react-dom/client";
import { App as AntdApp, ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter } from "react-router-dom";
import dayjs from "dayjs";
import "dayjs/locale/zh-cn";
import App from "./App";
import "./styles.css";

dayjs.locale("zh-cn");

const queryClient = new QueryClient();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: "#2457E6",
          colorInfo: "#2457E6",
          colorSuccess: "#13A47B",
          colorWarning: "#D99418",
          colorText: "#172033",
          colorTextSecondary: "#667085",
          colorBorder: "#E4E9F2",
          colorBgLayout: "#F4F6FA",
          borderRadius: 10,
          borderRadiusLG: 14,
          controlHeight: 36,
          fontFamily: '"HarmonyOS Sans SC", "MiSans", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif',
          boxShadowSecondary: "0 16px 40px rgba(12, 25, 48, 0.12)",
        },
        components: {
          Button: { primaryShadow: "0 6px 16px rgba(36, 87, 230, 0.22)", fontWeight: 600 },
          Card: { headerFontSize: 15, headerFontSizeSM: 14 },
          Menu: { itemBorderRadius: 9, itemHeight: 40 },
          Input: { activeShadow: "0 0 0 3px rgba(36, 87, 230, 0.10)" },
        },
      }}
    >
      <AntdApp>
        <QueryClientProvider client={queryClient}>
          <BrowserRouter>
            <App />
          </BrowserRouter>
        </QueryClientProvider>
      </AntdApp>
    </ConfigProvider>
  </React.StrictMode>
);
