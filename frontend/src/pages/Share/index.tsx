import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Button, Spin } from "antd";
import { RobotOutlined } from "@ant-design/icons";
import { getSharedConversation } from "../../services/assistant";
import type { ChatMessage } from "../../types/assistant";

export default function SharePage() {
  const { token } = useParams();
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [expired, setExpired] = useState(false);
  const [title, setTitle] = useState("分享对话");
  const [conversationId, setConversationId] = useState<string>();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [createdAt, setCreatedAt] = useState<string>();

  useEffect(() => {
    document.title = "AI Agent 智能自动化办公系统";
    const link =
      document.querySelector<HTMLLinkElement>("link[rel='icon']") ||
      document.head.appendChild(document.createElement("link"));
    link.rel = "icon";
    link.type = "image/svg+xml";
    link.href = "/ai-avatar.svg";
  }, []);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setLoading(true);
    void getSharedConversation(token)
      .then((data) => {
        if (cancelled) return;
        setTitle(data.title || "分享对话");
        setConversationId(data.id);
        setMessages(data.messages || []);
        const last = [...(data.messages || [])].reverse()[0];
        setCreatedAt(last?.created_at);
        document.title = `${data.title || "分享对话"} - AI Agent`;
      })
      .catch(() => {
        if (cancelled) return;
        setExpired(true);
        document.title = "链接已失效 - AI Agent";
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  const continueChat = () => {
    if (conversationId && token) {
      navigate(`/assistant?c=${encodeURIComponent(conversationId)}&s=${encodeURIComponent(token)}`);
      return;
    }
    if (conversationId) {
      navigate(`/assistant?c=${encodeURIComponent(conversationId)}`);
      return;
    }
    navigate("/assistant");
  };

  return (
    <div className="min-h-screen bg-white flex flex-col">
      <header className="h-14 px-5 flex items-center border-b border-[#eef2f8] sticky top-0 bg-white z-10">
        <div className="flex items-center gap-2">
          <img src="/ai-avatar.svg" alt="AI Agent" className="w-8 h-8" />
          <div className="flex flex-col">
            <span className="text-sm font-semibold text-gray-800 leading-tight">AI Agent</span>
            <span className="text-xs text-gray-500 leading-tight">智能自动化办公系统</span>
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-3xl w-full mx-auto px-5 py-8 pb-28">
        {loading && (
          <div className="py-24 flex justify-center">
            <Spin />
          </div>
        )}

        {!loading && expired && (
          <div className="text-center py-20 text-slate-500">
            <div className="text-lg font-medium text-slate-700 mb-2">分享链接已失效</div>
            <div className="text-sm">请让分享者重新生成链接，或直接进入助手开始新对话。</div>
          </div>
        )}

        {!loading && !expired && (
          <>
            <h1 className="text-3xl font-bold text-[#172033] mb-2">{title}</h1>
            <p className="text-sm text-slate-400 mb-8">
              {createdAt ? new Date(createdAt).toLocaleString() : ""} · 内容由 AI 生成，不能完全保障真实
            </p>
            <div className="space-y-4">
              {messages.map((item) => (
                <div
                  key={item.id}
                  className={item.role === "user" ? "flex justify-end" : "flex justify-start"}
                >
                  <div
                    className={`max-w-[86%] rounded-2xl px-4 py-3 text-[15px] leading-relaxed whitespace-pre-wrap ${
                      item.role === "user"
                        ? "bg-[#246BFE] text-white rounded-br-md"
                        : "bg-[#f5f7fb] text-slate-700 rounded-bl-md"
                    }`}
                  >
                    {item.content}
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </main>

      <div className="fixed bottom-0 inset-x-0 bg-gradient-to-t from-white via-white to-transparent pt-8 pb-6">
        <div className="max-w-3xl mx-auto px-5 flex justify-center">
          <Button
            type="primary"
            size="large"
            className="!h-12 !px-8 !rounded-full !text-base !font-medium"
            onClick={continueChat}
          >
            和Nova一起聊 →
          </Button>
        </div>
      </div>
    </div>
  );
}
