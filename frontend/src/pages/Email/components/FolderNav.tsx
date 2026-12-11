import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import {
  DeleteOutlined,
  FolderOpenOutlined,
  InboxOutlined,
  MailOutlined,
  PlusOutlined,
  SendOutlined,
  StarOutlined,
  WarningOutlined
} from "@ant-design/icons";
import { Avatar, Progress } from "antd";
import dayjs from "dayjs";

const FOLDERS: Array<{ key: string; label: string; icon: ReactNode }> = [
  { key: "inbox", label: "收件箱", icon: <InboxOutlined /> },
  { key: "starred", label: "星标邮件", icon: <StarOutlined /> },
  { key: "sent", label: "已发送", icon: <SendOutlined /> },
  { key: "drafts", label: "草稿箱", icon: <MailOutlined /> },
  { key: "trash", label: "已删除", icon: <DeleteOutlined /> },
  { key: "spam", label: "垃圾邮件", icon: <WarningOutlined /> },
  { key: "archived", label: "归档", icon: <FolderOpenOutlined /> }
];

const LABEL_COLORS: Record<string, string> = {
  客户沟通: "#246BFE",
  项目交付: "#22C55E",
  合同商务: "#F59E0B",
  财务相关: "#A855F7",
  市场活动: "#EC4899"
};

type Props = {
  accountEmail: string;
  unreadTotal: number;
  activeFolder: string;
  activeCategory?: string;
  folderCounts: Record<string, number>;
  categoryCounts: Record<string, number>;
  storage: { used_gb: number; total_gb: number };
  onFolderChange: (folder: string) => void;
  onCategoryChange: (category?: string) => void;
};

export default function FolderNav({
  accountEmail,
  unreadTotal,
  activeFolder,
  activeCategory,
  folderCounts,
  categoryCounts,
  storage,
  onFolderChange,
  onCategoryChange
}: Props) {
  const usedPercent = Math.min(100, Math.round((storage.used_gb / storage.total_gb) * 100));
  // 手机号登录时用末位数字作头像字，避免显示成 "1"
  const avatarLetter = /^1\d{10}$/.test(accountEmail.trim())
    ? accountEmail.trim().slice(-1)
    : (accountEmail.trim()[0] || "U").toUpperCase();
  const [now, setNow] = useState(() => dayjs());

  useEffect(() => {
    const tick = () => setNow(dayjs());
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, []);

  return (
    <aside className="w-[228px] shrink-0 h-full bg-[#fbfcfe] border-r border-[#e8edf5] flex flex-col">
      <div className="px-4 pt-4 pb-3">
        <div className="flex items-center justify-between mb-3">
          <span className="text-[12px] font-medium text-slate-400 tracking-wide">邮箱账户</span>
          <button
            type="button"
            className="h-6 w-6 rounded-md text-slate-400 hover:bg-white hover:text-[#246BFE] transition"
          >
            <PlusOutlined className="text-xs" />
          </button>
        </div>
        <div className="flex items-center gap-2.5 rounded-xl bg-white border border-[#e8edf5] px-2.5 py-2.5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <Avatar size={34} className="!bg-[#246BFE] shrink-0">
            {avatarLetter}
          </Avatar>
          <div className="min-w-0 flex-1">
            <div className="text-[13px] font-medium text-slate-800 truncate leading-tight">
              {accountEmail}
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5">当前时间 {now.format("HH:mm")}</div>
          </div>
          {unreadTotal > 0 && (
            <span className="shrink-0 min-w-5 h-5 px-1.5 rounded-full bg-[#246BFE] text-white text-[10px] font-semibold flex items-center justify-center">
              {unreadTotal > 99 ? "99+" : unreadTotal}
            </span>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-2.5 pb-3">
        <div className="space-y-0.5">
          {FOLDERS.map((f) => {
            const active = activeFolder === f.key && !activeCategory;
            return (
              <button
                key={f.key}
                type="button"
                onClick={() => {
                  onCategoryChange(undefined);
                  onFolderChange(f.key);
                }}
                className={`w-full flex items-center gap-2.5 px-3 h-9 rounded-lg text-[13px] transition ${
                  active
                    ? "bg-[#eef4ff] text-[#246BFE] font-semibold shadow-[inset_0_0_0_1px_rgba(36,107,254,0.08)]"
                    : "text-slate-600 hover:bg-white"
                }`}
              >
                <span className={`text-[14px] ${active ? "text-[#246BFE]" : "text-slate-400"}`}>
                  {f.icon}
                </span>
                <span className="flex-1 text-left">{f.label}</span>
                <span className={`text-[11px] tabular-nums ${active ? "text-[#246BFE]" : "text-slate-400"}`}>
                  {folderCounts[f.key] ?? 0}
                </span>
              </button>
            );
          })}
        </div>

        <div className="mt-5 px-1">
          <div className="flex items-center justify-between mb-2 px-2">
            <span className="text-[12px] font-medium text-slate-400 tracking-wide">标签</span>
            <PlusOutlined className="text-[11px] text-slate-400" />
          </div>
          <div className="space-y-0.5">
            {Object.keys(LABEL_COLORS).map((name) => {
              const active = activeCategory === name;
              return (
                <button
                  key={name}
                  type="button"
                  onClick={() => {
                    onFolderChange("inbox");
                    onCategoryChange(active ? undefined : name);
                  }}
                  className={`w-full flex items-center gap-2.5 px-2.5 h-8 rounded-lg text-[13px] transition ${
                    active ? "bg-[#eef4ff] text-[#246BFE] font-medium" : "text-slate-600 hover:bg-white"
                  }`}
                >
                  <span
                    className="h-2 w-2 rounded-full shrink-0 ring-2 ring-white shadow-sm"
                    style={{ background: LABEL_COLORS[name] }}
                  />
                  <span className="flex-1 text-left truncate">{name}</span>
                  <span className="text-[11px] text-slate-400 tabular-nums">
                    {categoryCounts[name] ?? 0}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      <div className="px-4 py-3.5 border-t border-[#e8edf5] bg-white/80">
        <div className="flex items-center justify-between text-[11px] text-slate-500 mb-2">
          <span>邮箱存储空间</span>
          <span className="tabular-nums text-slate-600">
            {storage.used_gb} GB / {storage.total_gb} GB
          </span>
        </div>
        <Progress
          percent={usedPercent}
          showInfo={false}
          strokeColor="#246BFE"
          railColor="#e8edf5"
          size={4}
        />
      </div>
    </aside>
  );
}
