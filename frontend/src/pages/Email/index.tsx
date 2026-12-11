import { useEffect, useMemo, useState } from "react";
import { Button, Tag, message, Alert } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MenuFoldOutlined, MenuUnfoldOutlined } from "@ant-design/icons";
import { useNavigate, useSearchParams } from "react-router-dom";
import FolderNav from "./components/FolderNav";
import EmailListPanel from "./components/EmailListPanel";
import EmailDetailPanel from "./components/EmailDetailPanel";
import AiAssistantPanel from "./components/AiAssistantPanel";
import ComposeEmailModal from "./components/ComposeEmailModal";
import CreateTaskModal from "./components/CreateTaskModal";
import SmartProcessConfirmModal, {
  type SmartProcessPrompt
} from "./components/SmartProcessConfirmModal";
import {
  createEmail,
  deleteEmail,
  fetchEmailDetail,
  fetchEmails,
  importEmlFiles,
  updateEmail
} from "../../services/email";
import { createCalendarEvent } from "../../services/calendar";
import {
  fetchPendingReview,
  resumeWorkflowReview,
  triggerWorkflowFromEmail
} from "../../services/workflow";
import { useNotificationStore } from "../../stores/notifications";
import type { EmailListItem } from "../../types/email";
import type { ComposeMode } from "./composeUtils";
import { formatAccountSender } from "./composeUtils";
import { parseWorkflowReviewMeta, type WorkflowReviewStatus } from "./workflowReviewMeta";
import { useAuthStore } from "../../stores/auth";
import dayjs from "dayjs";
import "./email.css";

export default function EmailPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  // 手机号登录后 email 为空，用 phone 作为账号标识（与 OA 一致）
  const accountEmail = user?.email?.trim() || user?.phone?.trim() || "";
  const accountSender = formatAccountSender(accountEmail, user?.name);
  const [folder, setFolder] = useState("inbox");
  const [category, setCategory] = useState<string | undefined>();
  const [statusFilter, setStatusFilter] = useState<"" | "unread" | "read">("");
  const [keyword, setKeyword] = useState("");
  const [debouncedKeyword, setDebouncedKeyword] = useState("");
  const [page, setPage] = useState(1);
  /** 审核成功后立即切换 UI，避免等详情刷新仍显示「待审核」 */
  const [localReviewStatus, setLocalReviewStatus] = useState<{
    emailId: number;
    status: WorkflowReviewStatus;
  } | null>(null);
  const pageSize = 8;
  const [selectedId, setSelectedId] = useState<number | undefined>();
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [aiOpen, setAiOpen] = useState(true);
  const [composeMode, setComposeMode] = useState<ComposeMode>("reply");
  const [composeOpen, setComposeOpen] = useState(false);
  const [taskOpen, setTaskOpen] = useState(false);
  const [smartPrompt, setSmartPrompt] = useState<SmartProcessPrompt | null>(null);
  const [smartModalOpen, setSmartModalOpen] = useState(false);
  /** 仅展示真实邮件：.eml 导入 + 系统会议邀请 */
  const mailSource = "upload" as const;

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedKeyword(keyword.trim()), 300);
    return () => window.clearTimeout(t);
  }, [keyword]);

  useEffect(() => {
    const folderQ = searchParams.get("folder");
    const idQ = searchParams.get("id");
    if (folderQ) setFolder(folderQ);
    if (idQ && /^\d+$/.test(idQ)) setSelectedId(Number(idQ));
  }, [searchParams]);

  useEffect(() => {
    setPage(1);
    // 仅筛选条件变化时清空选中；带 id 的深链由上面 effect 设置
    if (!searchParams.get("id")) setSelectedId(undefined);
  }, [folder, category, statusFilter, debouncedKeyword, accountEmail, searchParams]);

  const listQuery = useQuery({
    queryKey: [
      "emails",
      mailSource,
      accountEmail,
      folder,
      category,
      statusFilter,
      debouncedKeyword,
      page,
      pageSize
    ],
    queryFn: () =>
      fetchEmails({
        page,
        page_size: pageSize,
        folder,
        status: statusFilter || undefined,
        keyword: debouncedKeyword || undefined,
        category,
        source: mailSource,
        account_email: accountEmail
      }),
    enabled: Boolean(accountEmail)
  });

  const detailQuery = useQuery({
    queryKey: ["email-detail", selectedId],
    queryFn: () => fetchEmailDetail(selectedId!),
    enabled: !!selectedId
  });

  const patchMutation = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: Parameters<typeof updateEmail>[1] }) =>
      updateEmail(id, payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["emails"] });
      if (selectedId) {
        await queryClient.invalidateQueries({ queryKey: ["email-detail", selectedId] });
      }
    },
    onError: () => message.error("更新邮件失败")
  });

  const uploadMutation = useMutation({
    mutationFn: (files: File[]) => importEmlFiles(files, accountEmail),
    onSuccess: async (res) => {
      const imported = res.data?.imported || [];
      const failed = res.data?.failed || [];
      if (imported.length) {
        message.success(res.message || `已导入 ${imported.length} 封真实邮件`);
        setFolder("inbox");
        setCategory(undefined);
        setSelectedId(imported[0].id);
        await queryClient.invalidateQueries({ queryKey: ["emails"] });
        const first = imported[0];
        setSmartPrompt({
          emailId: first.id,
          subject: first.subject || "(无主题)",
          sender: first.sender
        });
        setSmartModalOpen(true);
        useNotificationStore.getState().push({
          kind: "workflow",
          title: "新邮件已导入",
          desc: `「${(first.subject || "无主题").slice(0, 28)}」可选择智能处理`,
          link: `/email?folder=inbox&id=${first.id}`
        });
      }
      if (failed.length) {
        message.warning(`${failed.length} 个文件解析失败：${failed[0].filename}`);
      }
      if (!imported.length && !failed.length) {
        message.warning("没有可导入的 .eml 文件");
      }
    },
    onError: () => message.error("上传解析失败，请确认后端已启动且文件为 .eml")
  });

  const smartProcessMutation = useMutation({
    mutationFn: (emailId: number) => triggerWorkflowFromEmail(emailId),
    onSuccess: async (res) => {
      setSmartModalOpen(false);
      const data = res.data;
      const status = String(data?.status || "");
      const workflowName = data?.workflow_name || "智能邮件处理";
      const taskId = String(data?.task_id || "");
      const workflowId = String(data?.workflow_id || "");

      await queryClient.invalidateQueries({ queryKey: ["emails"] });

      if (status === "waiting_human") {
        const draftId = (data?.output as { pending_review?: { draft_email_id?: number } } | undefined)
          ?.pending_review?.draft_email_id;
        message.success({
          content: (
            <span>
              「{workflowName}」已暂停待人工审核。请打开
              <button
                type="button"
                className="mx-1 text-[#246BFE] underline underline-offset-2"
                onClick={() => {
                  message.destroy();
                  setFolder("drafts");
                  setCategory(undefined);
                  if (draftId != null) setSelectedId(Number(draftId));
                }}
              >
                草稿箱
              </button>
              ，在本页直接点击「通过 / 驳回」
            </span>
          ),
          duration: 10
        });
        useNotificationStore.getState().push({
          id: taskId ? `workflow-review-${taskId}` : undefined,
          kind: "workflow",
          title: "工作流待人工审核",
          desc: `请在草稿箱通过或驳回「${workflowName}」`,
          link: draftId != null ? `/email?folder=drafts&id=${draftId}` : "/email?folder=drafts"
        });
        setFolder("drafts");
        if (draftId != null) setSelectedId(Number(draftId));
        return;
      }

      if (status === "success") {
        message.success(`「${workflowName}」执行完成`);
        useNotificationStore.getState().push({
          kind: "workflow",
          title: "智能处理完成",
          desc: `邮件「${String(data?.email_subject || "").slice(0, 24)}」已处理`,
          link: "/email"
        });
        return;
      }

      message.info(`工作流状态：${status || "unknown"}`);
    },
    onError: (err: unknown) => {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "触发失败");
      message.error(`智能处理失败：${detail}`);
    }
  });

  const openSmartProcessPrompt = (email: { id: number; subject?: string; sender?: string }) => {
    setSmartPrompt({
      emailId: email.id,
      subject: email.subject || "(无主题)",
      sender: email.sender
    });
    setSmartModalOpen(true);
  };

  const reviewMeta = useMemo(() => {
    const d = detailQuery.data;
    if (!d) return null;
    const parsed = parseWorkflowReviewMeta({
      subject: d.subject,
      body: d.body,
      category: d.category,
      snippet: d.snippet
    });
    if (!parsed) return null;
    if (localReviewStatus && localReviewStatus.emailId === d.id) {
      return { ...parsed, status: localReviewStatus.status };
    }
    return parsed;
  }, [detailQuery.data, localReviewStatus]);

  const resumeReviewMutation = useMutation({
    mutationFn: async ({
      decision,
      draft,
      comment
    }: {
      decision: "approve" | "reject";
      draft: string;
      comment?: string;
    }) => {
      if (!reviewMeta?.taskId || reviewMeta.status !== "pending") {
        throw new Error("当前草稿不是待审核状态");
      }
      let workflowId = reviewMeta.workflowId || "";
      if (!workflowId) {
        const pending = await fetchPendingReview(reviewMeta.taskId);
        workflowId = String(pending?.data?.workflow_id || "");
      }
      if (!workflowId) {
        throw new Error("未找到工作流 ID，请重新触发智能处理以生成带 workflow_id 的草稿");
      }
      return resumeWorkflowReview(workflowId, {
        task_id: reviewMeta.taskId,
        decision,
        draft,
        comment: comment || undefined,
        reviewer: accountEmail
      });
    },
    onSuccess: async (_res, vars) => {
      const nextStatus: WorkflowReviewStatus =
        vars.decision === "approve" ? "approved" : "rejected";
      if (selectedId != null) {
        setLocalReviewStatus({ emailId: selectedId, status: nextStatus });
      }
      message.success(
        vars.decision === "approve" ? "已通过，流程继续执行" : "已驳回，流程已按驳回分支继续"
      );
      useNotificationStore.getState().push({
        kind: "workflow",
        title: vars.decision === "approve" ? "审核已通过" : "审核已驳回",
        desc: `邮件草稿 #${selectedId ?? ""} 已处理`,
        link: "/email?folder=drafts"
      });
      await queryClient.invalidateQueries({ queryKey: ["emails"] });
      if (selectedId) {
        await queryClient.invalidateQueries({ queryKey: ["email-detail", selectedId] });
      }
    },
    onError: (err: unknown) => {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        (err instanceof Error ? err.message : "审核失败");
      message.error(String(detail));
    }
  });

  const sendMutation = useMutation({
    mutationFn: (payload: Parameters<typeof createEmail>[0]) => createEmail(payload),
    onSuccess: async (created) => {
      message.success(created.folder === "drafts" ? "已存草稿" : "邮件已发送");
      setComposeOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["emails"] });
    },
    onError: () => message.error("发送失败")
  });

  const taskMutation = useMutation({
    mutationFn: (payload: Parameters<typeof createCalendarEvent>[0]) => createCalendarEvent(payload),
    onSuccess: async (created) => {
      const day = dayjs(created.start_at).format("YYYY-MM-DD");
      message.success({
        content: (
          <span>
            已创建日程：{created.title}。可前往
            <button
              type="button"
              className="mx-1 text-[#246BFE] underline underline-offset-2"
              onClick={() => {
                message.destroy();
                navigate(`/calendar?day=${day}`);
              }}
            >
              「日程管理」
            </button>
            查看
          </span>
        ),
        duration: 6
      });
      setTaskOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["calendar"] });
    },
    onError: () => message.error("创建任务失败")
  });

  const items = listQuery.data?.items ?? [];
  const meta = listQuery.data;

  useEffect(() => {
    if (!items.length) {
      setSelectedId(undefined);
      return;
    }
    if (!selectedId || !items.some((i) => i.id === selectedId)) {
      setSelectedId(items[0].id);
    }
  }, [items, selectedId]);

  const onSelect = (id: number) => {
    setSelectedId(id);
    const item = items.find((i) => i.id === id);
    if (item?.status === "unread") {
      patchMutation.mutate({ id, payload: { status: "read" } });
    }
  };

  const onToggleStar = (item: EmailListItem) => {
    const next = !item.is_starred;
    patchMutation.mutate(
      { id: item.id, payload: { is_starred: next } },
      {
        onSuccess: async () => {
          await queryClient.invalidateQueries({ queryKey: ["emails"] });
          if (selectedId === item.id) {
            await queryClient.invalidateQueries({ queryKey: ["email-detail", item.id] });
          }
          message.success(next ? "已收藏" : "已取消收藏");
        }
      }
    );
  };

  const notifyTaskDone = (day?: string) => {
    const target = day || dayjs().add(1, "day").format("YYYY-MM-DD");
    message.info({
      content: (
        <span>
          可前往
          <button
            type="button"
            className="mx-1 text-[#246BFE] underline underline-offset-2"
            onClick={() => {
              message.destroy();
              navigate(`/calendar?day=${target}`);
            }}
          >
            「日程管理」
          </button>
          查看已创建任务（默认在 {target}）
        </span>
      ),
      duration: 8
    });
  };

  const openCompose = (mode: ComposeMode) => {
    if (!detailQuery.data) {
      message.warning("请先选择一封邮件");
      return;
    }
    setComposeMode(mode);
    setComposeOpen(true);
  };

  const currentIndex = useMemo(
    () => items.findIndex((i) => i.id === selectedId),
    [items, selectedId]
  );

  return (
    <div className="email-page h-full flex flex-col bg-[#f5f7fb]">
      {searchParams.get("from") === "multi-agent" && (
        <Alert
          type="info"
          showIcon
          banner
          message={
            searchParams.get("folder") === "drafts" || folder === "drafts"
              ? "来自多 Agent 协同 · 下方为协同生成的回复草稿，可编辑后发送"
              : "来自多 Agent 协同 · 请在此查看询价邮件；回复草稿在「草稿箱」"
          }
        />
      )}
      <div className="px-5 pt-3.5 pb-2.5 flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-[22px] font-semibold text-slate-800 m-0 tracking-tight">
              邮件 Agent
            </h1>
            <Tag className="!m-0 !rounded-full !border-0 !bg-[#eef4ff] !text-[#246BFE] !px-2.5 !text-[11px] !font-semibold">
              BETA
            </Tag>
          </div>
          <p className="text-[13px] text-slate-500 mt-1 mb-0">
            真实邮件箱：本地 .eml 导入与系统会议邀请（已移除演示种子）
          </p>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          <Button
            className="!rounded-lg !h-9"
            type={aiOpen ? "default" : "primary"}
            icon={aiOpen ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
            onClick={() => setAiOpen((v) => !v)}
          >
            {aiOpen ? "收起 AI" : "展开 AI"}
          </Button>
        </div>
      </div>

      {listQuery.isError ? (
        <div className="mx-5 mb-2.5 rounded-xl border border-red-100 bg-red-50 text-red-600 px-4 py-3 text-sm flex items-center justify-between">
          <span>邮件列表加载失败，请检查后端服务是否启动。</span>
          <Button size="small" onClick={() => listQuery.refetch()}>
            重试
          </Button>
        </div>
      ) : null}

      <div className="email-workspace flex-1 min-h-0 mx-5 mb-4 rounded-2xl border border-[#e8edf5] bg-white overflow-hidden flex">
        <FolderNav
          accountEmail={accountEmail}
          unreadTotal={meta?.unread_total || 0}
          activeFolder={folder}
          activeCategory={category}
          folderCounts={meta?.folder_counts || {}}
          categoryCounts={meta?.category_counts || {}}
          storage={meta?.storage || { used_gb: 0, total_gb: 10 }}
          onFolderChange={setFolder}
          onCategoryChange={setCategory}
        />

        <EmailListPanel
          folder={folder}
          total={meta?.total || 0}
          items={items}
          loading={listQuery.isLoading || listQuery.isFetching}
          keyword={keyword}
          statusFilter={statusFilter}
          selectedId={selectedId}
          selectedIds={selectedIds}
          page={page}
          pageSize={pageSize}
          mailSource={mailSource}
          uploading={uploadMutation.isPending}
          onUploadFiles={(files) => uploadMutation.mutate(files)}
          onKeywordChange={setKeyword}
          onStatusFilterChange={setStatusFilter}
          onSelect={onSelect}
          onToggleSelect={(id, checked) =>
            setSelectedIds((prev) => (checked ? [...prev, id] : prev.filter((x) => x !== id)))
          }
          onToggleStar={onToggleStar}
          onRefresh={() => listQuery.refetch()}
          onPageChange={setPage}
        />

        <EmailDetailPanel
          detail={detailQuery.data}
          loading={!!selectedId && detailQuery.isLoading}
          list={items}
          onBack={() => setSelectedId(undefined)}
          onDelete={() => {
            if (!selectedId) return;
            deleteEmail(selectedId, false)
              .then(async () => {
                message.success("已移动到已删除");
                setSelectedId(undefined);
                await queryClient.invalidateQueries({ queryKey: ["emails"] });
              })
              .catch(() => message.error("删除失败"));
          }}
          onMarkUnread={() => {
            if (!selectedId) return;
            patchMutation.mutate(
              { id: selectedId, payload: { status: "unread" } },
              { onSuccess: () => message.success("已标记为未读") }
            );
          }}
          onToggleStar={() => {
            if (!detailQuery.data) return;
            onToggleStar(detailQuery.data);
          }}
          onMoveArchive={() => {
            if (!selectedId) return;
            patchMutation.mutate(
              { id: selectedId, payload: { folder: "archived" } },
              {
                onSuccess: () => {
                  message.success("已归档");
                  setSelectedId(undefined);
                }
              }
            );
          }}
          onPrev={() => {
            if (currentIndex > 0) onSelect(items[currentIndex - 1].id);
          }}
          onNext={() => {
            if (currentIndex >= 0 && currentIndex < items.length - 1) {
              onSelect(items[currentIndex + 1].id);
            }
          }}
          onReply={() => openCompose("reply")}
          onReplyAll={() => openCompose("replyAll")}
          onForward={() => openCompose("forward")}
          onCreateTask={() => {
            if (!detailQuery.data) {
              message.warning("请先选择一封邮件");
              return;
            }
            setTaskOpen(true);
          }}
          onSmartProcess={() => {
            if (!detailQuery.data) {
              message.warning("请先选择一封邮件");
              return;
            }
            openSmartProcessPrompt(detailQuery.data);
          }}
          smartProcessing={smartProcessMutation.isPending}
          workflowReview={
            reviewMeta
              ? {
                  loading: resumeReviewMutation.isPending,
                  status: reviewMeta.status,
                  onApprove: (draft) =>
                    resumeReviewMutation.mutate({ decision: "approve", draft }),
                  onReject: (draft, comment) =>
                    resumeReviewMutation.mutate({ decision: "reject", draft, comment })
                }
              : null
          }
        />

        <AiAssistantPanel
          open={aiOpen}
          detail={detailQuery.data}
          onClose={() => setAiOpen(false)}
          onConvertTask={notifyTaskDone}
          onMarkImportant={() => {
            if (!selectedId) return;
            patchMutation.mutate(
              { id: selectedId, payload: { is_starred: true } },
              { onSuccess: () => message.success("已标记重要") }
            );
          }}
        />
      </div>

      <ComposeEmailModal
        open={composeOpen}
        mode={composeMode}
        detail={detailQuery.data}
        sending={sendMutation.isPending}
        onCancel={() => setComposeOpen(false)}
        onSend={({ to, subject, body, asDraft }) => {
          if (!to.trim() && !asDraft) {
            message.warning("请填写收件人");
            return;
          }
          sendMutation.mutate({
            subject: subject.trim() || "(无主题)",
            sender: accountSender,
            recipients: to.trim() || accountSender,
            body,
            folder: asDraft ? "drafts" : "sent",
            status: "read",
            source: "upload",
            mailbox: accountEmail,
            category: detailQuery.data?.category || "",
            is_external: detailQuery.data?.is_external
          });
        }}
      />

      <CreateTaskModal
        open={taskOpen}
        detail={detailQuery.data}
        submitting={taskMutation.isPending}
        onCancel={() => setTaskOpen(false)}
        onSubmit={(payload) => {
          taskMutation.mutate({
            ...payload,
            color: "#246BFE",
            send_invite: false,
            source: "email",
            related_email_id: detailQuery.data?.id
          });
        }}
      />

      <SmartProcessConfirmModal
        open={smartModalOpen}
        prompt={smartPrompt}
        loading={smartProcessMutation.isPending}
        onCancel={() => setSmartModalOpen(false)}
        onViewOnly={() => setSmartModalOpen(false)}
        onConfirm={() => {
          if (!smartPrompt) return;
          smartProcessMutation.mutate(smartPrompt.emailId);
        }}
      />
    </div>
  );
}
