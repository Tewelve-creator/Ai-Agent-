import { useRef, useState } from "react";
import {
  EllipsisOutlined,
  InboxOutlined,
  LeftOutlined,
  PaperClipOutlined,
  ReloadOutlined,
  RightOutlined,
  SearchOutlined,
  StarFilled,
  StarOutlined
} from "@ant-design/icons";
import { Checkbox, Empty, Input, Spin, message } from "antd";
import type { EmailListItem } from "../../../types/email";

const FOLDER_TITLE: Record<string, string> = {
  inbox: "收件箱",
  starred: "星标邮件",
  sent: "已发送",
  drafts: "草稿箱",
  trash: "已删除",
  spam: "垃圾邮件",
  archived: "归档"
};

function formatTime(iso: string) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function senderName(sender: string) {
  const m = sender.match(/^([^<]+)/);
  return (m?.[1] || sender).trim();
}

type Props = {
  folder: string;
  total: number;
  items: EmailListItem[];
  loading: boolean;
  keyword: string;
  statusFilter: "" | "unread" | "read";
  selectedId?: number;
  selectedIds: number[];
  page: number;
  pageSize: number;
  onKeywordChange: (v: string) => void;
  onStatusFilterChange: (v: "" | "unread" | "read") => void;
  onSelect: (id: number) => void;
  onToggleSelect: (id: number, checked: boolean) => void;
  onToggleStar: (item: EmailListItem) => void;
  onRefresh: () => void;
  onPageChange: (page: number) => void;
  uploading?: boolean;
  onUploadFiles?: (files: File[]) => void;
  mailSource?: "demo" | "upload";
};

export default function EmailListPanel({
  folder,
  total,
  items,
  loading,
  keyword,
  statusFilter,
  selectedId,
  selectedIds,
  page,
  pageSize,
  onKeywordChange,
  onStatusFilterChange,
  onSelect,
  onToggleSelect,
  onToggleStar,
  onRefresh,
  onPageChange,
  uploading = false,
  onUploadFiles,
  mailSource = "upload"
}: Props) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const takeEmlFiles = (list: FileList | File[]) => {
    const files = Array.from(list).filter((f) => f.name.toLowerCase().endsWith(".eml"));
    if (!files.length) {
      message.warning("请选择 .eml 邮件文件");
      return;
    }
    onUploadFiles?.(files);
  };

  return (
    <section data-coach="email-list" className="w-[332px] shrink-0 h-full bg-white border-r border-[#e8edf5] flex flex-col">
      <div className="px-4 pt-3.5 pb-0 border-b border-[#e8edf5]">
        <div className="flex items-center justify-between mb-3">
          <div className="text-[15px] font-semibold text-slate-800">
            {FOLDER_TITLE[folder] || folder}
            <span className="ml-1.5 text-slate-400 font-normal text-[13px]">{total}</span>
          </div>
          <div className="flex items-center gap-0.5 text-slate-400">
            <button
              type="button"
              className="h-8 w-8 rounded-lg hover:bg-[#f5f7fb] hover:text-[#246BFE] transition"
              onClick={onRefresh}
            >
              <ReloadOutlined />
            </button>
            <button
              type="button"
              className="h-8 w-8 rounded-lg hover:bg-[#f5f7fb] hover:text-[#246BFE] transition"
              title="上传 .eml"
              onClick={() => fileInputRef.current?.click()}
            >
              <InboxOutlined />
            </button>
            <button type="button" className="h-8 w-8 rounded-lg hover:bg-[#f5f7fb] transition">
              <EllipsisOutlined />
            </button>
          </div>
        </div>

        <Input
          allowClear
          prefix={<SearchOutlined className="text-slate-400" />}
          placeholder="搜索邮件"
          value={keyword}
          onChange={(e) => onKeywordChange(e.target.value)}
          className="email-search !mb-3"
        />

        <div className="flex items-end">
          {(
            [
              { key: "", label: "全部" },
              { key: "unread", label: "未读" },
              { key: "read", label: "已读" }
            ] as const
          ).map((tab) => (
            <button
              key={tab.key || "all"}
              type="button"
              onClick={() => onStatusFilterChange(tab.key)}
              className={`email-filter-tab ${statusFilter === tab.key ? "is-active" : ""}`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      <div
        className="flex-1 overflow-y-auto relative"
        onDragEnter={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={(e) => {
          if (e.currentTarget.contains(e.relatedTarget as Node)) return;
          setDragOver(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          takeEmlFiles(e.dataTransfer.files);
        }}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".eml,message/rfc822"
          multiple
          className="hidden"
          onChange={(e) => {
            if (e.target.files) takeEmlFiles(e.target.files);
            e.target.value = "";
          }}
        />
        {loading || uploading ? (
          <div className="absolute inset-0 flex items-center justify-center bg-white/70 z-10">
            <Spin description={uploading ? "正在解析 .eml…" : undefined} />
          </div>
        ) : null}

        {dragOver ? (
          <div className="email-drop-overlay">
            <InboxOutlined className="text-[28px] text-[#246BFE]" />
            <div className="mt-2 text-[13px] font-medium text-[#246BFE]">松开以上传 .eml 邮件</div>
          </div>
        ) : null}

        {!loading && !uploading && items.length === 0 ? (
          <div className="py-16 px-4">
            <Empty
              description={
                <div className="text-[13px] text-slate-500 leading-6">
                  真实邮件箱为空
                  <div>
                    请上传 Outlook/邮箱导出的 .eml 文件
                  </div>
                  <button
                    type="button"
                    className="mt-2 text-[#246BFE] hover:underline"
                    onClick={() => fileInputRef.current?.click()}
                  >
                    点击选择 .eml 文件
                  </button>
                </div>
              }
              image={Empty.PRESENTED_IMAGE_SIMPLE}
            />
          </div>
        ) : (
          items.map((item) => {
            const active = selectedId === item.id;
            const unread = item.status === "unread";
            return (
              <div
                key={item.id}
                role="button"
                tabIndex={0}
                onClick={() => onSelect(item.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") onSelect(item.id);
                }}
                className={`email-list-item px-3.5 py-3 border-b border-[#f0f3f8] cursor-pointer transition ${
                  active ? "is-active" : "hover:bg-[#f8fafc]"
                }`}
              >
                <div className="flex items-start gap-2.5">
                  <Checkbox
                    checked={selectedIds.includes(item.id)}
                    onClick={(e) => e.stopPropagation()}
                    onChange={(e) => onToggleSelect(item.id, e.target.checked)}
                    className="mt-0.5"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 mb-1">
                      {unread && (
                        <span className="h-1.5 w-1.5 rounded-full bg-[#246BFE] shrink-0" />
                      )}
                      <span
                        className={`text-[13px] truncate ${
                          unread ? "font-semibold text-slate-800" : "font-medium text-slate-700"
                        }`}
                      >
                        {senderName(item.sender)}
                      </span>
                      <span className="ml-auto text-[11px] text-slate-400 shrink-0 tabular-nums">
                        {formatTime(item.received_at)}
                      </span>
                    </div>
                    <div
                      className={`text-[13px] truncate mb-1 ${
                        unread ? "font-medium text-slate-800" : "text-slate-700"
                      }`}
                    >
                      {item.subject}
                    </div>
                    <div className="flex items-center gap-1.5">
                      <div className="text-[12px] text-slate-400 truncate flex-1 leading-5">
                        {item.snippet}
                      </div>
                      {item.has_attachment && (
                        <PaperClipOutlined className="text-slate-400 text-[12px] shrink-0" />
                      )}
                      <button
                        type="button"
                        className="shrink-0 leading-none"
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleStar(item);
                        }}
                      >
                        {item.is_starred ? (
                          <StarFilled style={{ color: "#FACC15", fontSize: 13 }} />
                        ) : (
                          <StarOutlined className="text-slate-300 text-[13px] hover:!text-[#FACC15]" />
                        )}
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>

      <div className="h-11 border-t border-[#e8edf5] flex items-center justify-center gap-4 text-[13px] text-slate-500 bg-[#fbfcfe]">
        <button
          type="button"
          disabled={page <= 1}
          className="h-7 w-7 rounded-md disabled:opacity-35 hover:bg-white hover:text-[#246BFE] transition"
          onClick={() => onPageChange(page - 1)}
        >
          <LeftOutlined className="text-[11px]" />
        </button>
        <span className="tabular-nums text-slate-600">
          {page} / {totalPages}
        </span>
        <button
          type="button"
          disabled={page >= totalPages}
          className="h-7 w-7 rounded-md disabled:opacity-35 hover:bg-white hover:text-[#246BFE] transition"
          onClick={() => onPageChange(page + 1)}
        >
          <RightOutlined className="text-[11px]" />
        </button>
      </div>
    </section>
  );
}
