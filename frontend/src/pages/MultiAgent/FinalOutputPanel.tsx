import type { ReactNode } from "react";
import { Button, message } from "antd";
import {
  CalendarOutlined,
  DownloadOutlined,
  ExportOutlined,
  FileExcelOutlined,
  FilePptOutlined,
  FileTextOutlined,
  LoadingOutlined,
  MailOutlined
} from "@ant-design/icons";
import { Link } from "react-router-dom";
import type { ExpectedOutputItem } from "../../services/agents";
import { downloadWithAuth } from "../../utils/ownerId";

const KIND_ICON: Record<string, { icon: ReactNode; className: string }> = {
  pptx: { icon: <FilePptOutlined />, className: "bg-orange-500 text-white" },
  xlsx: { icon: <FileExcelOutlined />, className: "bg-emerald-600 text-white" },
  email: { icon: <MailOutlined />, className: "bg-sky-600 text-white" },
  calendar: { icon: <CalendarOutlined />, className: "bg-violet-500 text-white" },
  doc: { icon: <FileTextOutlined />, className: "bg-slate-500 text-white" }
};

interface FinalOutputPanelProps {
  items: ExpectedOutputItem[];
  /** 无产物时的占位文案 */
  emptyHint?: string;
}

const STATUS_LABEL: Record<string, string> = {
  ready: "已完成",
  generating: "生成中",
  waiting: "等待中"
};

function triggerDownload(url: string, filename: string) {
  void downloadWithAuth(url, filename).catch(() => {
    message.error("下载失败，请刷新页面后重试");
  });
}

export default function FinalOutputPanel({
  items,
  emptyHint = "开始协同后，将展示产物与「去功能页查看」入口"
}: FinalOutputPanelProps) {
  const downloadable = items.filter((item) => item.status === "ready" && item.download_url);
  const navigable = items.filter((item) => item.status === "ready" && item.view_path);
  const allReady = items.length > 0 && items.every((item) => item.status === "ready");
  const readyCount = items.filter((item) => item.status === "ready").length;

  const handleDownloadAll = () => {
    if (!downloadable.length) return;
    downloadable.forEach((item) => {
      if (item.download_url) triggerDownload(item.download_url, item.name);
    });
  };

  return (
    <section className="h-full min-h-0 flex flex-col">
      <div className="flex items-center justify-between mb-2 shrink-0">
        <div className="text-sm font-semibold text-slate-800">最终输出</div>
        {items.length > 0 && (
          <span className="text-[11px] text-slate-400">
            {readyCount}/{items.length} 完成
          </span>
        )}
      </div>
      {items.length === 0 ? (
        <div className="flex-1 min-h-0 rounded-lg bg-slate-50 px-3 py-4 text-sm text-slate-400 flex items-center justify-center text-center">
          {emptyHint}
        </div>
      ) : (
        <>
          <div className="flex-1 min-h-0 overflow-auto space-y-2">
            {items.map((item) => {
              const visual = KIND_ICON[item.kind] ?? KIND_ICON.doc;
              const statusText = STATUS_LABEL[item.status] ?? "等待中";
              const statusClass =
                item.status === "ready"
                  ? "text-emerald-600"
                  : item.status === "generating"
                    ? "text-blue-600"
                    : "text-slate-400";
              return (
                <div
                  key={item.id}
                  className="flex items-center gap-3 rounded-lg border border-slate-200 px-2.5 py-2 bg-white"
                >
                  <span
                    className={`h-9 w-9 rounded-md flex items-center justify-center shrink-0 ${visual.className}`}
                  >
                    {visual.icon}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="text-sm text-slate-800 truncate">{item.name}</div>
                    <div className="text-[11px] text-slate-400">{item.meta}</div>
                  </div>
                  <div className="shrink-0 flex flex-col items-end gap-1.5">
                    <span className={`text-xs flex items-center gap-1 ${statusClass}`}>
                      {item.status === "generating" && <LoadingOutlined />}
                      {statusText}
                    </span>
                    <div className="flex flex-col items-end gap-1">
                      {item.view_path && item.status === "ready" && (
                        <Link to={item.view_path}>
                          <Button
                            type="primary"
                            size="small"
                            ghost
                            icon={<ExportOutlined />}
                            className="!text-[11px] !h-7 !px-2"
                          >
                            {item.view_label || "去查看"}
                          </Button>
                        </Link>
                      )}
                      {item.download_url && (
                        <button
                          type="button"
                          className="text-[11px] text-blue-600 hover:underline"
                          onClick={() => triggerDownload(item.download_url!, item.name)}
                        >
                          下载文件
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
          <div className="mt-2 shrink-0 space-y-2">
            {navigable.length > 0 && (
              <div className="text-[11px] text-slate-500 text-center leading-relaxed">
                点击每条右侧蓝色按钮，跳转到对应功能页查看业务结果
              </div>
            )}
            {downloadable.length > 0 && (
              <Button block type="primary" icon={<DownloadOutlined />} onClick={handleDownloadAll}>
                下载 PPT
              </Button>
            )}
            {downloadable.length === 0 && allReady && navigable.length === 0 && (
              <Button block disabled>无文件下载</Button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
