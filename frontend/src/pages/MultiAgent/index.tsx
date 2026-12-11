import { useEffect, useMemo, useState } from "react";
import { Button, Input, Tabs, Tag, Typography, message } from "antd";
import { ClusterOutlined, PlayCircleOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import { runMultiAgentTask, setupInquiryDemo } from "../../services/agents";
import CollaborationTimeline from "./CollaborationTimeline";
import CollaborationFlow from "./CollaborationFlow";
import FinalOutputPanel from "./FinalOutputPanel";
import MultiAgentHistoryPanel from "./MultiAgentHistoryPanel";
import MultiAgentWorkbench from "./MultiAgentWorkbench";
import { downloadWithAuth } from "../../utils/ownerId";
import { EXAMPLE_TASKS, useMultiAgentStore } from "../../stores/multiAgent";
import { enrichExpectedOutputs } from "../../utils/multiAgentLinks";
import { useAuthStore } from "../../stores/auth";
import { useNotificationStore } from "../../stores/notifications";

function nowTime() {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

export default function MultiAgentPage() {
  const navigate = useNavigate();
  const accountEmail = useAuthStore((s) => s.user?.email || "");
  const task = useMultiAgentStore((s) => s.task);
  const fileId = useMultiAgentStore((s) => s.fileId);
  const emailId = useMultiAgentStore((s) => s.emailId);
  const loading = useMultiAgentStore((s) => s.loading);
  const logs = useMultiAgentStore((s) => s.logs);
  const summary = useMultiAgentStore((s) => s.summary);
  const timeline = useMultiAgentStore((s) => s.timeline);
  const topology = useMultiAgentStore((s) => s.topology);
  const flowKey = useMultiAgentStore((s) => s.flowKey);
  const expectedOutputsRaw = useMultiAgentStore((s) => s.expectedOutputs);
  const expectedOutputs = useMemo(
    () => enrichExpectedOutputs(expectedOutputsRaw, task, fileId),
    [expectedOutputsRaw, task, fileId]
  );
  const taskId = useMultiAgentStore((s) => s.taskId);
  const status = useMultiAgentStore((s) => s.status);
  const setTask = useMultiAgentStore((s) => s.setTask);
  const setFileId = useMultiAgentStore((s) => s.setFileId);
  const setEmailId = useMultiAgentStore((s) => s.setEmailId);
  const beginRun = useMultiAgentStore((s) => s.beginRun);
  const applyRunResult = useMultiAgentStore((s) => s.applyRunResult);
  const appendLogs = useMultiAgentStore((s) => s.appendLogs);
  const setLoading = useMultiAgentStore((s) => s.setLoading);
  const markFailed = useMultiAgentStore((s) => s.markFailed);
  const [activeTab, setActiveTab] = useState("workbench");
  const [historyRefreshKey, setHistoryRefreshKey] = useState(0);
  const [setupLoading, setSetupLoading] = useState(false);

  useEffect(() => {
    const applyStep = (_step: number) => {
      // 输入/运行在顶栏；时间线与产物在「发起协同」
      setActiveTab("collab");
    };
    const onCoach = (event: Event) => {
      const detail = (event as CustomEvent<{ path?: string; step?: number }>).detail;
      if (detail?.path !== "/multi-agent") return;
      applyStep(Number(detail.step ?? 0));
    };
    window.addEventListener("aioffice-feature-coach", onCoach);
    if (new URLSearchParams(window.location.search).get("tutorial")) {
      applyStep(0);
    }
    return () => window.removeEventListener("aioffice-feature-coach", onCoach);
  }, []);

  const handleSetupInquiryDemo = async () => {
    setSetupLoading(true);
    try {
      const res = await setupInquiryDemo(accountEmail || undefined);
      const data = res.data;
      setTask(data.task);
      setFileId(data.file_id || "");
      setEmailId(data.email_id ? String(data.email_id) : "");
      message.success("已准备询价邮件、报价知识库与销售表，可直接开始协同");
    } catch (err) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "准备失败");
      message.error(String(detail));
    } finally {
      setSetupLoading(false);
    }
  };

  const logColor: Record<string, string> = useMemo(
    () => ({
      info: "text-slate-600",
      success: "text-emerald-600",
      warning: "text-amber-600",
      error: "text-red-600"
    }),
    []
  );

  const handleRun = async () => {
    const text = task.trim();
    if (!text) {
      message.warning("请先输入任务");
      return;
    }

    beginRun(text);

    try {
      const res = await runMultiAgentTask(text, {
        file_id: fileId.trim() || null,
        email_id: emailId.trim() ? Number(emailId.trim()) : null
      });
      const data = res.data;
      const output = data.output;

      const enrichedOutputs = enrichExpectedOutputs(
        output.expected_outputs || [],
        text,
        fileId.trim()
      );

      applyRunResult({
        taskId: data.task_id,
        status: data.status,
        plan: output.plan || [],
        selectedAgents: output.selected_agents || [],
        summary: output.summary || "",
        timeline: output.timeline || [],
        topology: output.topology || null,
        expectedOutputs: enrichedOutputs,
        logs: (output.logs || []).map((item) => ({
          time: item.time || nowTime(),
          level: item.level || "info",
          message: item.message,
          agent: item.agent
        }))
      });

      const draftEmailId = output.draft_email_id;
      const draftLink =
        draftEmailId != null
          ? `/email?folder=drafts&id=${draftEmailId}&from=multi-agent`
          : enrichedOutputs.find((o) => o.view_path)?.view_path;

      if (draftEmailId != null) {
        message.success({
          content: (
            <span>
              协同回复已写入草稿箱，请打开
              <button
                type="button"
                className="mx-1 text-[#246BFE] underline underline-offset-2"
                onClick={() => {
                  if (draftLink) navigate(draftLink);
                }}
              >
                草稿箱
              </button>
              查看完整正文
            </span>
          ),
          duration: 10
        });
        useNotificationStore.getState().push({
          title: "多 Agent 协同完成",
          desc: "回复草稿已写入邮件草稿箱",
          kind: "multi_agent",
          link: draftLink || "/multi-agent"
        });
      } else {
        useNotificationStore.getState().push({
          title: "多 Agent 协同完成",
          desc: text.length > 56 ? `${text.slice(0, 56)}…` : text,
          kind: "multi_agent",
          link: draftLink || "/multi-agent"
        });
      }

      const pptUrl = (output as { ppt_download_url?: string }).ppt_download_url;
      const pptName = (output as { ppt_filename?: string }).ppt_filename || "销售汇报.pptx";
      if (pptUrl) {
        message.success({
          content: (
            <span>
              PPT 已生成，{" "}
              <button
                type="button"
                className="text-blue-600 underline"
                onClick={() => {
                  void downloadWithAuth(pptUrl, pptName).catch(() =>
                    message.error("下载失败，请刷新页面后重试")
                  );
                }}
              >
                点击下载
              </button>
            </span>
          ),
          duration: 8
        });
      } else if (draftEmailId == null) {
        message.success("协同完成");
      }
      setHistoryRefreshKey((k) => k + 1);
      setActiveTab("workbench");
    } catch (error) {
      const ax = error as {
        response?: { data?: { detail?: string }; status?: number };
        code?: string;
        message?: string;
      };
      const detail =
        ax?.response?.data?.detail ||
        (error instanceof Error ? error.message : "network error");
      const status = ax?.response?.status;
      const timedOut = ax?.code === "ECONNABORTED" || /timeout/i.test(String(ax?.message || ""));
      if (timedOut) {
        setLoading(false);
        appendLogs([
          {
            time: nowTime(),
            level: "warning",
            message: "前台等待超时，协同任务可能仍在后台执行，请稍后到「执行历史」刷新查看结果。"
          }
        ]);
        setHistoryRefreshKey((k) => k + 1);
        setActiveTab("workbench");
        message.warning("等待时间较长，任务可能仍在后台执行，已切换到结果工作台");
        return;
      }
      message.error(
        status === 401
          ? "登录已失效，请刷新页面后重试协同"
          : `协同失败：${String(detail).slice(0, 120)}`
      );
      markFailed(`调用 /agents/run 失败：${detail}`);
    }
  };

  return (
    <div className="-m-6 h-[calc(100vh-64px)] max-h-[calc(100vh-64px)] overflow-hidden flex flex-col bg-[#f5f7fb]">
      <header className="shrink-0 px-4 py-2.5 border-b border-slate-200 bg-white flex items-center gap-4">
        <div className="shrink-0 w-[140px]" data-coach="multi-page-title">
          <Typography.Title level={5} className="!mb-0">
            <ClusterOutlined className="mr-1" />
            复杂任务 · 协同
          </Typography.Title>
        </div>
        <Input
          value={task}
          onChange={(e) => setTask(e.target.value)}
          placeholder="输入协同任务"
          onPressEnter={() => void handleRun()}
          className="!max-w-none"
          data-coach="multi-task-input"
        />
        <Input
          value={fileId}
          onChange={(e) => setFileId(e.target.value)}
          placeholder="Excel file_id"
          className="!w-[160px] shrink-0"
        />
        <Input
          value={emailId}
          onChange={(e) => setEmailId(e.target.value)}
          placeholder="email_id"
          className="!w-[100px] shrink-0"
        />
        <Button
          icon={<ThunderboltOutlined />}
          loading={setupLoading}
          onClick={() => void handleSetupInquiryDemo()}
        >
          准备询价演示
        </Button>
        <Button
          type="primary"
          icon={<PlayCircleOutlined />}
          loading={loading}
          onClick={() => void handleRun()}
          data-coach="multi-run"
        >
          开始协同
        </Button>
        {taskId && (
          <Tag
            className="!mr-0 shrink-0"
            color={status === "success" ? "success" : status === "failed" ? "error" : "processing"}
          >
            {status}
          </Tag>
        )}
      </header>

      <div className="shrink-0 px-4 py-2 flex flex-wrap gap-2 bg-[#f5f7fb] items-center">
        {EXAMPLE_TASKS.map((item) => (
          <button
            key={item}
            type="button"
            className={`text-xs px-2.5 py-1 rounded-full border transition ${
              task === item
                ? "border-blue-400 bg-white text-blue-700"
                : "border-slate-200 bg-white text-slate-500 hover:border-slate-300"
            }`}
            onClick={() => setTask(item)}
          >
            {item}
          </button>
        ))}
        <div className="ml-auto">
          <Tabs
            activeKey={activeTab}
            onChange={setActiveTab}
            size="small"
            items={[
              { key: "workbench", label: "结果 / 待裁决" },
              { key: "collab", label: "发起协同" },
              { key: "history", label: "执行历史" }
            ]}
          />
        </div>
      </div>

      {activeTab === "workbench" ? (
        <div className="flex-1 min-h-0 px-4 pb-3">
          <MultiAgentWorkbench
            refreshKey={historyRefreshKey}
            onStartCollab={() => setActiveTab("collab")}
          />
        </div>
      ) : activeTab === "history" ? (
        <div className="flex-1 min-h-0 px-4 pb-3">
          <MultiAgentHistoryPanel refreshKey={historyRefreshKey} />
        </div>
      ) : (
      <div className="flex-1 min-h-0 px-4 pb-3 grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_320px] gap-3 items-stretch">
        <div className="min-h-0 h-full flex flex-col gap-3">
          <div className="flex-1 min-h-0">
            <CollaborationFlow topology={topology} flowKey={flowKey} />
          </div>
          <footer className="shrink-0 rounded-xl border border-slate-200 bg-white px-3 py-2">
            <div className="text-xs font-semibold text-slate-700 mb-1">执行日志</div>
            <div className="max-h-[120px] overflow-auto font-mono text-[11px] space-y-0.5">
              {summary ? (
                <div className="mb-2 pb-2 border-b border-slate-100 text-slate-700 whitespace-pre-wrap font-sans leading-5 not-italic">
                  {summary}
                </div>
              ) : null}
              {logs.slice(-12).map((item, index) => (
                <div key={`${item.time}-${index}`} className={logColor[item.level] || "text-slate-600"}>
                  [{item.time}] {item.agent ? `(${item.agent}) ` : ""}
                  {item.message}
                </div>
              ))}
            </div>
          </footer>
        </div>

        <aside className="min-h-0 h-full flex flex-col gap-3 overflow-hidden">
          <div
            className="flex-1 min-h-0 rounded-xl border border-slate-200 bg-white px-3 py-3 overflow-hidden flex flex-col"
            data-coach="multi-timeline"
          >
            <div className="text-sm font-semibold text-slate-800 mb-2 shrink-0">协同时间线</div>
            <div className="flex-1 min-h-0 overflow-auto">
              <CollaborationTimeline items={timeline} />
            </div>
          </div>
          <div
            className="flex-1 min-h-0 rounded-xl border border-slate-200 bg-white px-3 py-3 overflow-hidden flex flex-col"
            data-coach="multi-output"
          >
            <FinalOutputPanel items={expectedOutputs} />
          </div>
        </aside>
      </div>
      )}
    </div>
  );
}
