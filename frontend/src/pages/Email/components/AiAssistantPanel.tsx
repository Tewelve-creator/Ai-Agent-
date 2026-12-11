import { useEffect, useState } from "react";
import {
  CloseOutlined,
  FileTextOutlined,
  StarOutlined,
  ThunderboltOutlined
} from "@ant-design/icons";
import { Button, Modal, Progress, Tag, Tooltip, message } from "antd";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { EmailDetail } from "../../../types/email";
import {
  classifyEmail,
  extractEmail,
  replyEmail,
  summarizeEmail
} from "../../../services/email";
import { checkCalendarConflict, createCalendarEvent } from "../../../services/calendar";
import { useAuthStore } from "../../../stores/auth";
import dayjs from "dayjs";
import { toLocalISO } from "../../../utils/datetime";
import { planTodoSchedules, listScheduleCandidateLabels } from "../extractSchedule";

type Props = {
  open: boolean;
  detail?: EmailDetail;
  onClose: () => void;
  onConvertTask: (day?: string) => void;
  onMarkImportant: () => void;
};

type ExtractData = {
  sender?: string;
  subject?: string;
  demands?: string[];
  todos?: string[];
  dates?: string[];
  attachments?: string[];
  meeting_hint?: boolean;
};

function useFakeProgress(pending: boolean, resetKey?: string | number) {
  const [progress, setProgress] = useState(0);

  useEffect(() => {
    setProgress(0);
  }, [resetKey]);

  useEffect(() => {
    if (!pending) return;
    setProgress(8);
    const timer = window.setInterval(() => {
      setProgress((p) => Math.min(p + 4 + Math.random() * 8, 90));
    }, 320);
    return () => window.clearInterval(timer);
  }, [pending]);

  useEffect(() => {
    if (pending || progress < 100) return;
    const t = window.setTimeout(() => setProgress(0), 900);
    return () => window.clearTimeout(t);
  }, [pending, progress]);

  return [progress, setProgress] as const;
}

function progressLabel(progress: number, labels: [string, string, string, string]) {
  if (progress >= 100) return labels[3];
  if (progress < 28) return labels[0];
  if (progress < 58) return labels[1];
  return labels[2];
}

function formatLlmError(raw: string): string {
  if (!raw) return "";
  if (raw.includes("AuthenticationError") || raw.includes("API key format is incorrect")) {
    return "大模型 API Key 无效或未配置，请在项目根目录 .env 中填写火山方舟的 LLM_API_KEY 和 LLM_MODEL（推理接入点 ID）。";
  }
  if (raw.includes("InvalidSubscription")) {
    return "火山 Coding Plan 未开通。办公系统请改用标准接口 api/v3 + 模型 ID（如 glm-5-2-260617）。";
  }
  if (raw.includes("未配置 LLM")) {
    return "未配置大模型，当前使用规则回退生成结果。";
  }
  return raw.length > 120 ? `${raw.slice(0, 120)}…` : raw;
}

export default function AiAssistantPanel({
  open,
  detail,
  onClose,
  onConvertTask,
  onMarkImportant
}: Props) {
  const queryClient = useQueryClient();
  const accountEmail =
    useAuthStore((s) => s.user?.email?.trim() || s.user?.phone?.trim()) || "";
  const [summary, setSummary] = useState("");
  const [reply, setReply] = useState("");
  const [extract, setExtract] = useState<ExtractData | null>(null);
  const [category, setCategory] = useState<string>("");
  const [modeHint, setModeHint] = useState("");
  const [llmError, setLlmError] = useState("");

  useEffect(() => {
    setSummary("");
    setReply("");
    setExtract(null);
    setCategory(detail?.category || "");
    setModeHint("");
    setLlmError("");
  }, [detail?.id, detail?.category]);

  const applyAiMeta = (output: Record<string, unknown>, successText: string) => {
    const mode = String(output.mode || "");
    const err = String(output.llm_error || "");
    setModeHint(mode);
    setLlmError(err);
    if (mode === "llm") {
      message.success(`${successText}（已调用大模型）`);
    } else if (err) {
      message.warning(`${successText}（大模型失败，已规则回退）`);
    } else {
      message.success(successText);
    }
  };

  const summarizeMut = useMutation({
    mutationFn: () => summarizeEmail(detail!.id),
    onSuccess: (res) => {
      const output = (res.output || {}) as Record<string, unknown>;
      setSummary(String(output.summary || ""));
      setSummaryProgress(100);
      applyAiMeta(output, "摘要已生成");
    },
    onError: () => {
      setSummaryProgress(0);
      message.error("摘要生成失败");
    }
  });

  const classifyMut = useMutation({
    mutationFn: () => classifyEmail(detail!.id, true),
    onSuccess: async (res) => {
      const output = (res.output || {}) as Record<string, unknown>;
      const cat = String(output.category || "");
      setCategory(cat);
      setClassifyProgress(100);
      applyAiMeta(output, `已分类为：${cat}`);
      await queryClient.invalidateQueries({ queryKey: ["emails"] });
      await queryClient.invalidateQueries({ queryKey: ["email-detail", detail!.id] });
    },
    onError: () => {
      setClassifyProgress(0);
      message.error("分类失败");
    }
  });

  const extractMut = useMutation({
    mutationFn: () => extractEmail(detail!.id),
    onSuccess: (res) => {
      const output = (res.output || {}) as Record<string, unknown>;
      setExtract((output.extract as ExtractData) || null);
      setExtractProgress(100);
      applyAiMeta(output, "关键信息已提取");
    },
    onError: () => {
      setExtractProgress(0);
      message.error("提取失败");
    }
  });

  const replyMut = useMutation({
    mutationFn: () => replyEmail(detail!.id),
    onSuccess: (res) => {
      const output = (res.output || {}) as Record<string, unknown>;
      setReply(String(output.reply || ""));
      if (output.extract) setExtract(output.extract as ExtractData);
      setReplyProgress(100);
      applyAiMeta(output, "回复建议已生成");
    },
    onError: (err) => {
      setReplyProgress(0);
      const timedOut =
        Boolean(err) &&
        typeof err === "object" &&
        "code" in err &&
        (err as { code?: string }).code === "ECONNABORTED";
      message.error(timedOut ? "回复生成超时，请再试一次" : "回复生成失败");
    }
  });

  const convertMut = useMutation({
    mutationFn: async () => {
      let ex = extract;
      let todos = ex?.todos || [];
      if (!todos.length) {
        const res = await extractEmail(detail!.id);
        const output = (res.output || {}) as Record<string, unknown>;
        ex = (output.extract as ExtractData) || {};
        setExtract(ex);
        todos = ex.todos || [];
      }
      if (!todos.length) throw new Error("no-todos");

      // 导入信封：按正文/提取日期写日程，不用收件时间
      const corpus = [detail!.subject, detail!.body, ...(ex?.demands || []), ...(ex?.todos || [])];
      const plans = planTodoSchedules(todos, ex?.dates || [], corpus, 6);

      // 协作文档第三阶段：邮件→提取→冲突检测→创建日程
      type Hit = {
        todo: string;
        range: string;
        overlaps: Array<{ title: string; range: string }>;
      };
      const hits: Hit[] = [];
      for (let i = 0; i < plans.length; i++) {
        const plan = plans[i];
        const conflict = await checkCalendarConflict(
          toLocalISO(plan.start),
          toLocalISO(plan.end),
          undefined,
          accountEmail
        );
        if (!conflict.has_conflict) continue;
        hits.push({
          todo: todos[i],
          range: `${plan.start.format("MM-DD HH:mm")} – ${plan.end.format("HH:mm")}`,
          overlaps: (conflict.conflicts || []).map((c) => ({
            title: c.title,
            range: `${dayjs(c.start_at).format("MM-DD HH:mm")} – ${dayjs(c.end_at).format("HH:mm")}`
          }))
        });
      }

      let force = false;
      if (hits.length) {
        const ok = await new Promise<boolean>((resolve) => {
          Modal.confirm({
            title: "检测到日程冲突",
            width: 480,
            content: (
              <div className="space-y-3 max-h-[360px] overflow-auto pr-1">
                <div className="text-[13px] text-slate-600">
                  有 {hits.length} 项待办时段与现有日程重叠。确认后将强制写入全部 {plans.length}{" "}
                  项。
                </div>
                {hits.map((h) => (
                  <div
                    key={`${h.todo}-${h.range}`}
                    className="rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-2.5"
                  >
                    <div className="text-[13px] font-semibold text-slate-800 leading-5 break-words">
                      待写入：{h.todo}
                    </div>
                    <div className="text-[12px] text-amber-800 mt-1">计划时段 {h.range}</div>
                    <div className="mt-2 space-y-1.5">
                      {h.overlaps.map((o) => (
                        <div
                          key={`${o.title}-${o.range}`}
                          className="rounded-lg bg-white border border-amber-100 px-2.5 py-1.5"
                        >
                          <div className="text-[12px] text-slate-700 leading-5 break-words">
                            冲突于：{o.title}
                          </div>
                          <div className="text-[11px] text-slate-400 mt-0.5">{o.range}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            ),
            okText: "继续创建",
            cancelText: "取消",
            onOk: () => resolve(true),
            onCancel: () => resolve(false)
          });
        });
        if (!ok) throw new Error("conflict-cancelled");
        force = true;
      }

      const created = [];
      for (let i = 0; i < plans.length; i++) {
        const plan = plans[i];
        created.push(
          await createCalendarEvent(
            {
              title: todos[i],
              description: `来自邮件 #${detail!.id}：${detail!.subject}\n排期来源：信封正文日期 ${plan.label}`,
              start_at: toLocalISO(plan.start),
              end_at: toLocalISO(plan.end),
              location: "",
              event_type: "my",
              color: "#246BFE",
              participants: detail!.sender,
              send_invite: false,
              source: "email",
              related_email_id: detail!.id,
              account_email: accountEmail
            },
            force,
            accountEmail
          )
        );
      }
      return { created, plans };
    },
    onSuccess: async ({ created, plans }) => {
      const day = dayjs(created[0]?.start_at).format("YYYY-MM-DD");
      const days = [...new Set(plans.map((p) => p.label))].join("、");
      const usedExtractDate = plans.some((p) => p.source !== "fallback_tomorrow");
      message.success(
        usedExtractDate
          ? `已按信封日期写入日程：${days}（共 ${created.length} 项）`
          : `未识别到正文日期，已默认排到明天（共 ${created.length} 项）`
      );
      await queryClient.invalidateQueries({ queryKey: ["calendar"] });
      onConvertTask(day);
    },
    onError: (err: unknown) => {
      if (err instanceof Error && err.message === "conflict-cancelled") {
        message.info("已取消写入日程");
        return;
      }
      if (err instanceof Error && err.message === "no-todos") {
        message.error("未识别到待办事项，请先点击“提取”并确认提取结果中包含待办事项");
        return;
      }

      // 不要把日程接口、鉴权或数据库错误伪装成“请先提取关键信息”。
      // 这样用户可以根据真实失败原因处理问题。
      let detail = "转为任务失败";
      if (err && typeof err === "object" && "response" in err) {
        const response = (err as { response?: { data?: unknown } }).response;
        const data = response?.data;
        if (data && typeof data === "object") {
          const payload = data as { detail?: unknown; message?: unknown };
          detail = String(payload.detail || payload.message || detail);
        }
      } else if (err instanceof Error && err.message) {
        detail = err.message;
      }
      message.error(detail.length > 180 ? `${detail.slice(0, 180)}…` : detail);
    }
  });

  const [summaryProgress, setSummaryProgress] = useFakeProgress(
    summarizeMut.isPending,
    detail?.id
  );
  const [classifyProgress, setClassifyProgress] = useFakeProgress(
    classifyMut.isPending,
    detail?.id
  );
  const [extractProgress, setExtractProgress] = useFakeProgress(
    extractMut.isPending,
    detail?.id
  );
  const [replyProgress, setReplyProgress] = useFakeProgress(replyMut.isPending, detail?.id);

  if (!open) return null;

  const scheduleDates = detail
    ? listScheduleCandidateLabels(
        extract?.dates || [],
        detail.subject,
        detail.body,
        extract?.todos || []
      )
    : [];

  const summaryStage = progressLabel(summaryProgress, [
    "正在读取邮件…",
    "正在调用大模型…",
    "正在生成摘要…",
    "摘要已生成"
  ]);
  const classifyStage = progressLabel(classifyProgress, [
    "正在分析主题与正文…",
    "正在调用大模型…",
    "正在匹配业务标签…",
    "分类完成"
  ]);
  const extractStage = progressLabel(extractProgress, [
    "正在扫描正文要点…",
    "正在调用大模型…",
    "正在整理需求与待办…",
    "提取完成"
  ]);
  const replyStage = progressLabel(replyProgress, [
    "正在分析邮件…",
    "正在调用大模型…",
    "正在撰写回复…",
    "回复已生成"
  ]);

  const busy =
    summarizeMut.isPending ||
    classifyMut.isPending ||
    extractMut.isPending ||
    replyMut.isPending ||
    convertMut.isPending;

  return (
    <aside className="w-[304px] shrink-0 h-full bg-[#fbfcfe] border-l border-[#e8edf5] flex flex-col">
      <div className="h-12 px-4 border-b border-[#e8edf5] flex items-center justify-between shrink-0 bg-white">
        <div className="flex items-center gap-2 font-semibold text-slate-800 text-[14px]">
          <span className="h-6 w-6 rounded-md bg-[#eef4ff] text-[#246BFE] flex items-center justify-center text-[12px]">
            ✦
          </span>
          AI 助手
        </div>
        <button
          type="button"
          className="h-8 w-8 rounded-lg hover:bg-[#f5f7fb] text-slate-400 transition"
          onClick={onClose}
        >
          <CloseOutlined />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-3.5 space-y-3">
        {modeHint ? (
          <div className="text-[11px] text-slate-400 px-1">
            引擎：{modeHint === "llm" ? "大模型 GLM" : "规则回退（未真正调用成功）"}
          </div>
        ) : null}
        {llmError ? (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-800 leading-5">
            {formatLlmError(llmError)}
          </div>
        ) : null}

        <section data-coach="email-result" className="email-ai-card">
          <div className="flex items-center justify-between mb-2.5">
            <div className="text-[13px] font-semibold text-slate-700">AI 摘要</div>
            <Button data-coach="email-summary"
              size="small"
              type="primary"
              className="email-ai-solid-btn !rounded-full !h-7 !px-3 !text-[12px]"
              loading={summarizeMut.isPending}
              disabled={!detail || busy}
              onClick={() => detail && summarizeMut.mutate()}
            >
              {summarizeMut.isPending ? "总结中" : "一键总结"}
            </Button>
          </div>
          {summarizeMut.isPending || summaryProgress > 0 ? (
            <div className="mb-2.5">
              <Progress
                percent={Math.round(summaryProgress)}
                size="small"
                status={summarizeMut.isPending ? "active" : "success"}
                strokeColor="#246BFE"
              />
              <div className="text-[11px] text-slate-400 -mt-1">{summaryStage}</div>
            </div>
          ) : null}
          <p className="text-[13px] text-slate-600 leading-6 m-0">
            {summarizeMut.isPending
              ? "正在生成摘要，请稍候…"
              : summary || (detail ? "点击「一键总结」生成摘要" : "选择邮件后可生成摘要")}
          </p>
        </section>

        <section className="email-ai-card">
          <div className="flex items-center justify-between mb-2.5">
            <div className="text-[13px] font-semibold text-slate-700">邮件分类</div>
            <Button
              size="small"
              type="primary"
              className="email-ai-solid-btn !rounded-full !h-7 !px-3 !text-[12px]"
              loading={classifyMut.isPending}
              disabled={!detail || busy}
              onClick={() => detail && classifyMut.mutate()}
            >
              {classifyMut.isPending ? "分类中" : "AI 分类"}
            </Button>
          </div>
          {classifyMut.isPending || classifyProgress > 0 ? (
            <div className="mb-2.5">
              <Progress
                percent={Math.round(classifyProgress)}
                size="small"
                status={classifyMut.isPending ? "active" : "success"}
                strokeColor="#246BFE"
              />
              <div className="text-[11px] text-slate-400 -mt-1">{classifyStage}</div>
            </div>
          ) : null}
          <div className="flex flex-wrap gap-1.5">
            {classifyMut.isPending ? (
              <Tag className="!m-0 !rounded-full !border-0 !bg-slate-100 !text-slate-400">
                正在识别标签…
              </Tag>
            ) : category ? (
              <Tag className="!m-0 !rounded-full !border-0 !bg-[#eef4ff] !text-[#246BFE] !px-2.5">
                {category}
              </Tag>
            ) : (
              <Tag className="!m-0 !rounded-full !border-0 !bg-slate-100 !text-slate-500">
                待分类
              </Tag>
            )}
            {detail?.is_external && (
              <Tag className="!m-0 !rounded-full !border-0 !bg-[#fef2f2] !text-[#ef4444] !px-2.5">
                外部邮件
              </Tag>
            )}
          </div>
        </section>

        <section className="email-ai-card !bg-white">
          <div className="flex items-center justify-between mb-2.5">
            <div className="text-[13px] font-semibold text-slate-700">关键信息提取</div>
            <Button
              size="small"
              type="primary"
              className="email-ai-solid-btn !rounded-full !h-7 !px-3 !text-[12px]"
              loading={extractMut.isPending}
              disabled={!detail || busy}
              onClick={() => detail && extractMut.mutate()}
            >
              {extractMut.isPending ? "提取中" : "提取"}
            </Button>
          </div>
          {extractMut.isPending || extractProgress > 0 ? (
            <div className="mb-2.5">
              <Progress
                percent={Math.round(extractProgress)}
                size="small"
                status={extractMut.isPending ? "active" : "success"}
                strokeColor="#246BFE"
              />
              <div className="text-[11px] text-slate-400 -mt-1">{extractStage}</div>
            </div>
          ) : null}
          {detail ? (
            <div className="space-y-2.5 text-[12.5px] text-slate-600 leading-5">
              <div>
                <span className="text-slate-400">发件人：</span>
                {extract?.sender || detail.sender}
              </div>
              <div className="min-w-0">
                <span className="text-slate-400 shrink-0">主题：</span>
                <Tooltip title={extract?.subject || detail.subject} placement="topLeft">
                  <span className="email-ai-subject">{extract?.subject || detail.subject}</span>
                </Tooltip>
              </div>
              <div>
                <span className="text-slate-400">收件时间：</span>
                {new Date(detail.received_at).toLocaleString()}
              </div>
              <div>
                <div className="text-slate-400 mb-1">信封排期日（非收件日）：</div>
                {extractMut.isPending ? (
                  <div className="text-slate-400">正在识别日期…</div>
                ) : scheduleDates.length ? (
                  <div className="flex flex-wrap gap-1.5">
                    {scheduleDates.map((d) => (
                      <Tag key={d} color="blue" className="!m-0 !rounded-full">
                        {d}
                      </Tag>
                    ))}
                  </div>
                ) : (
                  <div className="text-slate-400">未识别到正文日期；转为任务时将默认明天</div>
                )}
              </div>
              <div>
                <div className="text-slate-400 mb-1">客户需求：</div>
                {extractMut.isPending ? (
                  <div className="text-slate-400">正在识别需求…</div>
                ) : extract?.demands?.length ? (
                  <ul className="list-disc pl-4 space-y-1 m-0">
                    {extract.demands.map((d) => (
                      <li key={d}>{d}</li>
                    ))}
                  </ul>
                ) : (
                  <div className="text-slate-400">点击「提取」识别需求</div>
                )}
              </div>
              <div>
                <div className="text-slate-400 mb-1">待办事项：</div>
                {extractMut.isPending ? (
                  <div className="text-slate-400">正在识别待办…</div>
                ) : extract?.todos?.length ? (
                  <ul className="list-disc pl-4 space-y-1 m-0">
                    {extract.todos.map((t) => (
                      <li key={t}>{t}</li>
                    ))}
                  </ul>
                ) : (
                  <div className="text-slate-400">点击「提取」识别待办</div>
                )}
              </div>
              <div>
                <span className="text-slate-400">附件：</span>
                {detail.attachment_meta?.length
                  ? detail.attachment_meta.map((a) => a.name).join("、")
                  : "无"}
              </div>
            </div>
          ) : (
            <div className="text-[13px] text-slate-400">暂无数据</div>
          )}
        </section>

        <section className="email-ai-card">
          <div className="flex items-center justify-between mb-2.5">
            <div className="text-[13px] font-semibold text-slate-700">智能回复建议</div>
            <Button
              size="small"
              type="primary"
              className="email-ai-solid-btn !rounded-full !h-7 !px-3 !text-[12px]"
              icon={<ThunderboltOutlined />}
              loading={replyMut.isPending}
              disabled={!detail || busy}
              onClick={() => detail && replyMut.mutate()}
            >
              {replyMut.isPending ? "生成中" : "生成回复"}
            </Button>
          </div>
          {replyMut.isPending || replyProgress > 0 ? (
            <div className="mb-2.5">
              <Progress
                percent={Math.round(replyProgress)}
                size="small"
                status={replyMut.isPending ? "active" : "success"}
                strokeColor="#246BFE"
              />
              <div className="text-[11px] text-slate-400 -mt-1">{replyStage}</div>
            </div>
          ) : null}
          <pre className="text-[12.5px] text-slate-600 whitespace-pre-wrap font-sans leading-6 m-0 max-h-36 overflow-auto">
            {replyMut.isPending
              ? "正在生成回复，请稍候…"
              : reply || (detail ? "点击「生成回复」获取建议" : "选择邮件后可生成回复建议")}
          </pre>
          {reply ? (
            <button
              type="button"
              className="text-[12px] text-[#246BFE] mt-2 hover:underline"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(reply);
                  message.success("已复制完整回复");
                } catch {
                  message.info(reply);
                }
              }}
            >
              复制完整建议
            </button>
          ) : null}
        </section>
      </div>

      <div className="p-3 border-t border-[#e8edf5] grid grid-cols-2 gap-2 shrink-0 bg-white">
        <Button
          type="primary"
          className="email-ai-solid-btn !h-9 !rounded-lg"
          icon={<FileTextOutlined />}
          loading={convertMut.isPending}
          disabled={!detail || busy}
          onClick={() => detail && convertMut.mutate()}
        >
          转为任务
        </Button>
        <Button
          className="!h-9 !rounded-lg"
          icon={<StarOutlined className="text-amber-400" />}
          onClick={onMarkImportant}
        >
          标记重要
        </Button>
      </div>
    </aside>
  );
}
