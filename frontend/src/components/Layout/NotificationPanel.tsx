import {
  CheckCircleOutlined,
  FilePptOutlined,
  ShareAltOutlined,
  UploadOutlined
} from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import { useNotificationStore, type AppNotification } from "../../stores/notifications";

function kindIcon(kind: AppNotification["kind"]) {
  if (kind === "ppt") return <FilePptOutlined className="text-red-400" />;
  if (kind === "upload") return <UploadOutlined className="text-emerald-500" />;
  if (kind === "share") return <ShareAltOutlined className="text-blue-500" />;
  return <CheckCircleOutlined className="text-slate-400" />;
}

export default function NotificationPanel() {
  const navigate = useNavigate();
  const notifications = useNotificationStore((s) => s.items);
  const unreadCount = useNotificationStore((s) => s.items.filter((n) => !n.read).length);
  const markRead = useNotificationStore((s) => s.markRead);
  const markAllRead = useNotificationStore((s) => s.markAllRead);

  return (
    <div className="w-[320px] max-h-[360px] overflow-auto bg-white rounded-lg shadow-lg border border-[#e8eef7]">
      <div className="flex items-center justify-between px-3 py-2 border-b border-[#eef2f8]">
        <span className="text-sm font-semibold text-slate-800">消息通知</span>
        <button
          type="button"
          className="text-xs text-[#246BFE] hover:underline disabled:text-slate-300"
          disabled={unreadCount === 0}
          onClick={() => markAllRead()}
        >
          全部已读
        </button>
      </div>
      {notifications.length === 0 ? (
        <div className="px-3 py-8 text-center text-xs text-slate-400">暂无通知</div>
      ) : (
        <div className="py-1">
          {notifications.slice(0, 8).map((n) => (
            <button
              key={n.id}
              type="button"
              className={`w-full text-left px-3 py-2.5 flex gap-2.5 hover:bg-[#f5f8ff] border-b border-[#f5f7fb] last:border-0 ${
                n.read ? "opacity-70" : ""
              }`}
              onClick={() => {
                markRead(n.id);
                if (n.kind === "ppt") navigate("/ppt");
                else if (n.kind === "share" || n.kind === "chat" || n.kind === "upload") navigate("/assistant");
              }}
            >
              <div className="mt-0.5 shrink-0">{kindIcon(n.kind)}</div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  {!n.read && <span className="h-1.5 w-1.5 rounded-full bg-[#246BFE] shrink-0" />}
                  <span className="text-sm font-medium text-slate-800 truncate">{n.title}</span>
                </div>
                <div className="text-xs text-slate-400 truncate mt-0.5">{n.desc}</div>
              </div>
              <span className="text-[11px] text-slate-400 shrink-0">{n.time}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
