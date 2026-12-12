import { useEffect as useCoachEffect } from "react";
import { useCoachView } from "../../components/Layout/useCoachView";
import { useEffect, useMemo, useState } from "react";
import {
  Button,
  Checkbox,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Progress,
  Select,
  Spin,
  Steps,
  Table,
  Tag,
  message
} from "antd";
import type { ColumnsType } from "antd/es/table";
import {
  CheckCircleOutlined,
  FileTextOutlined,
  WarningOutlined
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { actOAFlow, createOAFlow, deleteOAFlow, fetchOADetail, fetchOAFlows, suggestOAApproval } from "../../services/oa";
import { subscribeRealtime } from "../../services/realtime";
import type { FlowScope, OAFlow } from "../../types/oa";
import { useAuthStore } from "../../stores/auth";
import { useNotificationStore } from "../../stores/notifications";
import {
  canApproveOAFlow,
  defaultOAScope,
  hasPermission
} from "../../constants/roles";

const TRANSFER_OPTIONS = [
  "部门经理 · 周生栋",
  "HR 专员 · 李敏",
  "财务审批 · 王芳",
  "法务审核 · 陈律师",
  "总经理 · 徐宏卓"
];

type ActKind = "approve" | "reject" | "transfer";

/** 与邮件/日程 AI 一致：调用中假进度到 90%，结束冲到 100% */
function useFakeProgress(pending: boolean, resetKey?: string | number | null) {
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

function aiProgressLabel(progress: number) {
  if (progress >= 100) return "建议已生成";
  if (progress < 28) return "读取审批单与附件…";
  if (progress < 55) return "检索制度知识库…";
  if (progress < 82) return "调用大模型生成建议…";
  return "整理风险与制度依据…";
}

const SCOPES: Array<{ key: FlowScope; label: string }> = [
  { key: "todo", label: "待我审批" },
  { key: "mine", label: "我发起的" },
  { key: "done", label: "已处理" },
  { key: "cc", label: "抄送我的" }
];

const QUICK_TYPES = [
  { type: "leave", title: "请假申请", color: "#246BFE", bg: "#eef4ff" },
  { type: "reimburse", title: "报销申请", color: "#22C55E", bg: "#ecfdf5" },
  { type: "trip", title: "出差申请", color: "#F59E0B", bg: "#fffbeb" },
  { type: "purchase", title: "采购申请", color: "#A855F7", bg: "#f5f3ff" },
  { type: "contract", title: "合同审批", color: "#EF4444", bg: "#fef2f2" },
  { type: "seal", title: "用印申请", color: "#0EA5E9", bg: "#f0f9ff" }
];

const STATUS_MAP: Record<string, { color: string; text: string }> = {
  pending: { color: "orange", text: "待审批" },
  approved: { color: "green", text: "已通过" },
  rejected: { color: "red", text: "已驳回" },
  draft: { color: "default", text: "草稿" }
};

type QuickType = (typeof QUICK_TYPES)[number];

function defaultDetail(type: string): Record<string, string | number> {
  const today = dayjs();
  switch (type) {
    case "leave":
      return {
        leave_type: "年假",
        start_date: today.add(3, "day").format("YYYY-MM-DD"),
        end_date: today.add(5, "day").format("YYYY-MM-DD"),
        days: 3,
        reason: "处理个人事务",
        emergency_contact: "13800001111"
      };
    case "reimburse":
      return {
        amount: 1280,
        category: "差旅",
        expense_date: today.format("YYYY-MM-DD"),
        reason: "客户拜访交通与住宿"
      };
    case "trip":
      return {
        city: "上海",
        days: 2,
        start_date: today.add(7, "day").format("YYYY-MM-DD"),
        purpose: "客户拜访与方案评审"
      };
    case "purchase":
      return {
        budget: 8500,
        item: "会议室显示设备",
        quantity: 2,
        reason: "替换老化投影设备"
      };
    case "contract":
      return {
        partner: "TechCorp",
        contract_amount: 120000,
        period: "1 年",
        summary: "软件服务合作协议"
      };
    case "seal":
      return {
        seal_type: "公章",
        copies: 2,
        document: "合作协议盖章页",
        reason: "对外签约用印"
      };
    default:
      return {};
  }
}

function defaultAttachments(type: string): Array<{ name: string; size: string }> {
  const map: Record<string, Array<{ name: string; size: string }>> = {
    leave: [
      { name: "请假申请表.pdf", size: "256 KB" },
      { name: "行程安排.xlsx", size: "88 KB" }
    ],
    reimburse: [{ name: "发票汇总.pdf", size: "412 KB" }],
    trip: [{ name: "出差行程.xlsx", size: "96 KB" }],
    purchase: [{ name: "采购报价单.pdf", size: "180 KB" }],
    contract: [{ name: "合同草案.pdf", size: "1.2 MB" }],
    seal: [{ name: "用印文件.pdf", size: "320 KB" }]
  };
  return map[type] || [];
}

export default function OAPage() {
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  // 手机号登录后 email 可能为空，用 phone 作为账号标识，否则列表查询不会发起
  const accountEmail = user?.email?.trim() || user?.phone?.trim() || "";
  const canCreate = hasPermission(user?.permissions, "oa:create");
  const canApproveAny = hasPermission(user?.permissions, "oa:approve");
  const [scope, setScope] = useState<FlowScope>(() => defaultOAScope(user?.role));
  const [coachScope] = useCoachView("/oa", "");
  useCoachEffect(() => {
    if (coachScope === "mine" || coachScope === "todo") setScope(coachScope);
  }, [coachScope]);
  const [page, setPage] = useState(1);
  const [flowType, setFlowType] = useState<string | undefined>();
  const [status, setStatus] = useState<string | undefined>();
  const [keyword, setKeyword] = useState("");
  const [selectedId, setSelectedId] = useState<number | undefined>();
  const [comment, setComment] = useState("");
  const [pendingAction, setPendingAction] = useState<ActKind>("approve");
  const [transferTo, setTransferTo] = useState(TRANSFER_OPTIONS[0]);
  const [aiOpen, setAiOpen] = useState(true);
  const [createOpen, setCreateOpen] = useState(false);
  const [creatingType, setCreatingType] = useState<QuickType | null>(null);
  const [attachNames, setAttachNames] = useState<string[]>([]);
  const [form] = Form.useForm();
  const [aiSuggest, setAiSuggest] = useState<{
    recommendation?: string;
    confidence?: number;
    comment?: string;
    checks?: Array<{ item: string; status: string; message: string }>;
    risks?: string[];
    policy_refs?: string[];
    mode?: string;
  } | null>(null);

  const listQuery = useQuery({
    queryKey: ["oa", accountEmail, user?.role, scope, page, flowType, status, keyword],
    queryFn: () =>
      fetchOAFlows({
        scope,
        page,
        page_size: 6,
        flow_type: flowType,
        status,
        keyword: keyword || undefined,
        account_email: accountEmail
      }),
    enabled: Boolean(accountEmail)
  });

  const detailQuery = useQuery({
    queryKey: ["oa-detail", accountEmail, selectedId],
    queryFn: () => fetchOADetail(selectedId!, accountEmail),
    enabled: !!selectedId && Boolean(accountEmail)
  });

  const items = listQuery.data?.items ?? [];

  useEffect(() => {
    setPage(1);
    setSelectedId(undefined);
  }, [scope, flowType, status, keyword]);

  useEffect(() => {
    if (!items.length) {
      setSelectedId(undefined);
      return;
    }
    // 当前选中不在本页/本 Tab 列表里时，自动选中第一条，避免详情和列表对不上
    if (!selectedId || !items.some((x) => x.id === selectedId)) {
      setSelectedId(items[0].id);
    }
  }, [items, selectedId]);

  useEffect(() => {
    // 实时：审批产生/流转、审批单变更 → 静默刷新列表与详情，无需手动刷新页面
    return subscribeRealtime((event) => {
      if (event.type === "oa_flows_changed") {
        void queryClient.invalidateQueries({ queryKey: ["oa"] });
        if (selectedId) {
          void queryClient.invalidateQueries({ queryKey: ["oa-detail", accountEmail, selectedId] });
        }
        return;
      }
      if (event.type === "notification" && event.data?.kind === "oa") {
        void queryClient.invalidateQueries({ queryKey: ["oa"] });
        if (selectedId) {
          void queryClient.invalidateQueries({ queryKey: ["oa-detail", accountEmail, selectedId] });
        }
      }
    });
  }, [queryClient, accountEmail, selectedId]);

  useEffect(() => {
    setAiSuggest(null);
    setPendingAction("approve");
    setComment("");
  }, [selectedId]);

  const actMutation = useMutation({
    mutationFn: ({
      id,
      action,
      transfer_to
    }: {
      id: number;
      action: ActKind;
      transfer_to?: string;
    }) => actOAFlow(id, { action, comment, transfer_to }, accountEmail),
    onSuccess: async (_data, vars) => {
      const label =
        vars.action === "approve" ? "已同意" : vars.action === "reject" ? "已驳回" : "已转交";
      message.success(label);
      setComment("");
      setPendingAction("approve");
      await queryClient.invalidateQueries({ queryKey: ["oa"] });
      if (selectedId) await queryClient.invalidateQueries({ queryKey: ["oa-detail", selectedId] });
      await useNotificationStore.getState().syncFromServer();
    },
    onError: (err: unknown) => {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data
        ?.detail;
      message.error(typeof detail === "string" ? detail : "审批失败");
    }
  });

  const createMutation = useMutation({
    mutationFn: createOAFlow,
    onSuccess: async (data) => {
      const isDraft = data.status === "draft";
      message.success(isDraft ? `草稿已保存：${data.flow_no}` : `已发起：${data.flow_no}`);
      setCreateOpen(false);
      setCreatingType(null);
      form.resetFields();
      setAttachNames([]);
      setScope(isDraft || !canApproveAny ? "mine" : defaultOAScope(user?.role));
      await queryClient.invalidateQueries({ queryKey: ["oa"] });
      setSelectedId(data.id);
      await useNotificationStore.getState().syncFromServer();
    },
    onError: () => message.error("发起失败")
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => deleteOAFlow(id, accountEmail),
    onSuccess: async (_data, id) => {
      message.success("已删除审批单");
      if (selectedId === id) setSelectedId(undefined);
      await queryClient.invalidateQueries({ queryKey: ["oa"] });
      await queryClient.removeQueries({ queryKey: ["oa-detail", id] });
    },
    onError: () => message.error("删除失败")
  });

  const [aiBusy, setAiBusy] = useState(false);
  const [aiProgress, setAiProgress] = useFakeProgress(aiBusy, selectedId);
  const aiMut = useMutation({
    mutationFn: async () => {
      setAiBusy(true);
      return suggestOAApproval(selectedId!, accountEmail);
    },
    onSuccess: (res) => {
      const output = (res.output || {}) as NonNullable<typeof aiSuggest>;
      setAiSuggest(output);
      if (output.comment) setComment(output.comment);
      const rec = String(output.recommendation || "").toLowerCase();
      if (rec.includes("reject") || rec.includes("驳回")) setPendingAction("reject");
      else if (rec.includes("transfer") || rec.includes("转交")) setPendingAction("transfer");
      else setPendingAction("approve");
      setAiProgress(100);
      setAiBusy(false);
      const mode = String(output.mode || "");
      if (mode.includes("llm")) {
        message.success("AI 审批建议已生成（已调用大模型）");
      } else {
        message.success(`AI 审批建议已生成（引擎：${mode || "规则"}）`);
      }
    },
    onError: () => {
      setAiProgress(0);
      setAiBusy(false);
      message.error("AI 建议生成失败");
    }
  });

  const openCreate = (q: QuickType) => {
    setCreatingType(q);
    const detail = defaultDetail(q.type);
    const atts = defaultAttachments(q.type);
    form.setFieldsValue({
      title: q.title,
      content: `${q.title}（快捷发起）`,
      ...detail
    });
    setAttachNames(atts.map((a) => a.name));
    setCreateOpen(true);
  };

  const submitCreate = async (asDraft = false) => {
    if (!creatingType) return;
    const values = await form.validateFields();
    const { title, content, ...detailFields } = values;
    const allAtt = defaultAttachments(creatingType.type);
    const attachments = allAtt.filter((a) => attachNames.includes(a.name));
    createMutation.mutate({
      title: title || creatingType.title,
      flow_type: creatingType.type,
      content: content || `${creatingType.title}（快捷发起）`,
      applicant: accountEmail.split("@")[0] || "用户",
      department: "产品研发部",
      scope: "mine",
      status: asDraft ? "draft" : "pending",
      detail: detailFields,
      attachments,
      account_email: accountEmail
    });
  };

  const submitApproval = () => {
    if (!selectedId) return;
    const current = detailQuery.data;
    if (
      !current ||
      !canApproveOAFlow(user?.role, user?.permissions, {
        flow_type: current.flow_type,
        current_node: current.current_node,
        status: current.status
      })
    ) {
      message.warning("当前身份无权审批该单据");
      return;
    }
    if (pendingAction === "transfer" && !transferTo.trim()) {
      message.warning("请选择转交对象");
      return;
    }
    if (!comment.trim() && pendingAction !== "approve") {
      message.warning(pendingAction === "reject" ? "驳回请填写审批意见" : "转交请填写说明");
      return;
    }
    actMutation.mutate({
      id: selectedId,
      action: pendingAction,
      transfer_to: pendingAction === "transfer" ? transferTo : undefined
    });
  };

  const roleHint =
    user?.role === "employee"
      ? "员工视角：可发起申请，待办需部门经理 / HR / 财务处理"
      : user?.role === "dept_manager"
        ? "部门经理：处理「部门经理审批」节点的待办"
        : user?.role === "hr"
          ? "HR：处理请假 / 出差 / 用印到「HR审批」的单据"
          : user?.role === "finance"
            ? "财务：处理报销 / 采购到「财务审批」的单据"
            : "管理员：可审批全部待办节点";

  const detailFields = useMemo(() => {
    if (!creatingType) return null;
    switch (creatingType.type) {
      case "leave":
        return (
          <>
            <Form.Item name="leave_type" label="请假类型" rules={[{ required: true }]}>
              <Select
                options={["年假", "事假", "病假", "调休"].map((v) => ({ value: v, label: v }))}
              />
            </Form.Item>
            <Form.Item name="start_date" label="开始日期" rules={[{ required: true }]}>
              <Input placeholder="YYYY-MM-DD" />
            </Form.Item>
            <Form.Item name="end_date" label="结束日期" rules={[{ required: true }]}>
              <Input placeholder="YYYY-MM-DD" />
            </Form.Item>
            <Form.Item name="days" label="天数" rules={[{ required: true }]}>
              <InputNumber min={0.5} step={0.5} className="!w-full" />
            </Form.Item>
            <Form.Item name="reason" label="事由" rules={[{ required: true }]}>
              <Input.TextArea rows={2} />
            </Form.Item>
            <Form.Item name="emergency_contact" label="紧急联系人">
              <Input />
            </Form.Item>
          </>
        );
      case "reimburse":
        return (
          <>
            <Form.Item name="amount" label="金额" rules={[{ required: true }]}>
              <InputNumber min={1} className="!w-full" addonAfter="元" />
            </Form.Item>
            <Form.Item name="category" label="费用类型" rules={[{ required: true }]}>
              <Select
                options={["差旅", "餐饮", "交通", "办公"].map((v) => ({ value: v, label: v }))}
              />
            </Form.Item>
            <Form.Item name="expense_date" label="发生日期" rules={[{ required: true }]}>
              <Input placeholder="YYYY-MM-DD" />
            </Form.Item>
            <Form.Item name="reason" label="报销说明" rules={[{ required: true }]}>
              <Input.TextArea rows={2} />
            </Form.Item>
          </>
        );
      case "trip":
        return (
          <>
            <Form.Item name="city" label="目的地" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="days" label="天数" rules={[{ required: true }]}>
              <InputNumber min={1} className="!w-full" />
            </Form.Item>
            <Form.Item name="start_date" label="出发日期" rules={[{ required: true }]}>
              <Input placeholder="YYYY-MM-DD" />
            </Form.Item>
            <Form.Item name="purpose" label="出差目的" rules={[{ required: true }]}>
              <Input.TextArea rows={2} />
            </Form.Item>
          </>
        );
      case "purchase":
        return (
          <>
            <Form.Item name="item" label="采购物品" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="budget" label="预算金额" rules={[{ required: true }]}>
              <InputNumber min={1} className="!w-full" addonAfter="元" />
            </Form.Item>
            <Form.Item name="quantity" label="数量" rules={[{ required: true }]}>
              <InputNumber min={1} className="!w-full" />
            </Form.Item>
            <Form.Item name="reason" label="采购原因" rules={[{ required: true }]}>
              <Input.TextArea rows={2} />
            </Form.Item>
          </>
        );
      case "contract":
        return (
          <>
            <Form.Item name="partner" label="对方主体" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="contract_amount" label="合同金额" rules={[{ required: true }]}>
              <InputNumber min={1} className="!w-full" addonAfter="元" />
            </Form.Item>
            <Form.Item name="period" label="合作期限" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="summary" label="合同摘要" rules={[{ required: true }]}>
              <Input.TextArea rows={2} />
            </Form.Item>
          </>
        );
      case "seal":
        return (
          <>
            <Form.Item name="seal_type" label="用印类型" rules={[{ required: true }]}>
              <Select options={["公章", "合同章", "财务章"].map((v) => ({ value: v, label: v }))} />
            </Form.Item>
            <Form.Item name="document" label="用印文件" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="copies" label="份数" rules={[{ required: true }]}>
              <InputNumber min={1} className="!w-full" />
            </Form.Item>
            <Form.Item name="reason" label="用印事由" rules={[{ required: true }]}>
              <Input.TextArea rows={2} />
            </Form.Item>
          </>
        );
      default:
        return null;
    }
  }, [creatingType]);

  const columns: ColumnsType<OAFlow> = [
    {
      title: "流程名称",
      dataIndex: "title",
      render: (title, row) => (
        <div>
          <div className="font-medium text-slate-800">{title}</div>
          <div className="text-[11px] text-slate-400">{row.flow_no}</div>
        </div>
      )
    },
    { title: "申请人", dataIndex: "applicant", width: 90 },
    { title: "部门", dataIndex: "department", width: 120 },
    { title: "当前节点", dataIndex: "current_node", width: 130 },
    {
      title: "状态",
      dataIndex: "status",
      width: 100,
      render: (s: string) => {
        const m = STATUS_MAP[s] || STATUS_MAP.pending;
        return <Tag color={m.color}>{m.text}</Tag>;
      }
    },
    {
      title: "提交时间",
      dataIndex: "submitted_at",
      width: 160,
      render: (v: string) => dayjs(v).format("YYYY-MM-DD HH:mm")
    },
    {
      title: "操作",
      width: 140,
                  render: (_, row) => (
        <div className="flex items-center gap-2">
          <Button
            type="link"
            className="!px-0"
            onClick={(e) => {
              e.stopPropagation();
              setSelectedId(row.id);
            }}
          >
            {canApproveOAFlow(user?.role, user?.permissions, row) ? "处理" : "查看"}
          </Button>
          {(hasPermission(user?.permissions, "*") ||
            row.scope === "mine" ||
            row.status === "draft") && (
            <Popconfirm
              title="删除这条审批单？"
              description="删除后不可恢复"
              okText="删除"
              cancelText="取消"
              okButtonProps={{ danger: true, loading: deleteMutation.isPending }}
              onConfirm={(e) => {
                e?.stopPropagation();
                deleteMutation.mutate(row.id);
              }}
              onCancel={(e) => e?.stopPropagation()}
            >
              <Button
                type="link"
                danger
                className="!px-0"
                onClick={(e) => e.stopPropagation()}
              >
                删除
              </Button>
            </Popconfirm>
          )}
        </div>
      )
    }
  ];

  const detail = detailQuery.data;
  const canActSelected = Boolean(
    detail &&
      canApproveOAFlow(user?.role, user?.permissions, {
        flow_type: detail.flow_type,
        current_node: detail.current_node,
        status: detail.status
      })
  );

  return (
    <div className="h-full flex bg-[#f5f7fb]">
      <div className="flex-1 min-w-0 flex flex-col px-5 pt-3.5 pb-3 overflow-hidden">
        <div className="shrink-0 flex items-center justify-between mb-2">
          <div>
            <h1 className="text-[20px] font-semibold text-slate-800 m-0">OA 办公管理</h1>
            <p className="text-[13px] text-slate-500 mt-1 mb-0">
              {user?.roleLabel ? `${user.roleLabel} · ` : ""}
              {roleHint}
            </p>
          </div>
          <Button onClick={() => setAiOpen((v) => !v)}>{aiOpen ? "收起 AI" : "展开 AI"}</Button>
        </div>

        <div className="shrink-0 flex gap-1 mb-2 border-b border-[#e8edf5]">
          {SCOPES.map((s) => (
            <button
              key={s.key}
              data-coach={`oa-${s.key}`}
              type="button"
              onClick={() => setScope(s.key)}
              className={`px-4 h-9 text-[13px] relative ${
                scope === s.key ? "text-[#246BFE] font-semibold" : "text-slate-500"
              }`}
            >
              {s.label}
              {listQuery.data?.counts?.[s.key] ? (
                <span className="ml-1 text-[11px] text-slate-400">
                  {listQuery.data.counts[s.key]}
                </span>
              ) : null}
              {scope === s.key && (
                <span className="absolute left-3 right-3 bottom-0 h-0.5 bg-[#246BFE] rounded-full" />
              )}
            </button>
          ))}
        </div>

        {canCreate ? (
          <div data-coach="oa-create" className="shrink-0 flex flex-wrap gap-2 mb-2">
            {QUICK_TYPES.map((q) => (
              <button
                key={q.type}
                type="button"
                onClick={() => openCreate(q)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#e8edf5] bg-white px-2.5 py-1.5 text-[12px] font-medium text-slate-700 hover:border-[#c9dbff] transition"
              >
                <span
                  className="h-5 w-5 rounded flex items-center justify-center text-[11px] font-bold"
                  style={{ background: q.bg, color: q.color }}
                >
                  {q.title.slice(0, 1)}
                </span>
                {q.title}
              </button>
            ))}
          </div>
        ) : (
          <div className="shrink-0 mb-2 text-[12px] text-slate-400">
            当前身份无权发起审批，仅可处理待办。
          </div>
        )}

        <div className="shrink-0 flex flex-wrap gap-2 mb-2">
          <Select
            allowClear
            placeholder="审批类型"
            className="!w-36"
            value={flowType}
            onChange={setFlowType}
            options={QUICK_TYPES.map((q) => ({ value: q.type, label: q.title }))}
          />
          <Select
            allowClear
            placeholder="状态"
            className="!w-32"
            value={status}
            onChange={setStatus}
            options={[
              { value: "pending", label: "待审批" },
              { value: "approved", label: "已通过" },
              { value: "rejected", label: "已驳回" }
            ]}
          />
          <Input.Search
            allowClear
            placeholder="搜索流程名称/申请人/单号"
            className="!w-72"
            onSearch={setKeyword}
          />
        </div>

        <div className="flex-1 min-h-0 flex flex-col gap-2.5">
          <div data-coach="oa-list" className="flex-1 min-h-0 rounded-2xl border border-[#e8edf5] bg-white shadow-sm overflow-hidden flex flex-col">
            <div className="shrink-0 h-10 px-4 border-b border-[#e8edf5] flex items-center justify-between bg-gradient-to-r from-[#f8fafc] to-white">
              <span className="text-[13px] font-semibold text-slate-700">审批列表</span>
              <span className="text-[11px] text-slate-400">
                本页 {items.length} 条 · 共 {listQuery.data?.total ?? 0} 条
              </span>
            </div>
            <div className="flex-1 min-h-0 overflow-auto">
              {listQuery.isLoading ? (
                <div className="py-12 flex justify-center">
                  <Spin />
                </div>
              ) : (
                <Table
                  rowKey="id"
                  size="small"
                  columns={columns}
                  dataSource={items}
                  pagination={{
                    current: page,
                    pageSize: 6,
                    total: listQuery.data?.total || 0,
                    onChange: setPage,
                    showSizeChanger: false,
                    size: "small",
                    showTotal: (t) => `共 ${t} 条`
                  }}
                  onRow={(row) => ({
                    onClick: () => setSelectedId(row.id),
                    className: selectedId === row.id ? "bg-[#f3f7ff]" : "cursor-pointer"
                  })}
                  locale={{ emptyText: <Empty description="暂无审批单" /> }}
                />
              )}
            </div>
          </div>

          <div className="shrink-0 h-[248px] rounded-2xl border border-[#e8edf5] bg-white shadow-sm overflow-hidden flex flex-col">
            <div className="shrink-0 h-10 px-4 border-b border-[#e8edf5] flex items-center justify-between bg-gradient-to-r from-[#f8fafc] to-white">
              <div className="flex items-center gap-2 min-w-0">
                <span className="text-[13px] font-semibold text-slate-700">选中详情</span>
                {detail ? (
                  <span className="truncate text-[11px] text-slate-400">{detail.flow_no}</span>
                ) : null}
              </div>
                  {detail ? (
                <div className="flex items-center gap-2">
                  <Tag color={STATUS_MAP[detail.status]?.color || "orange"} className="!m-0">
                    {STATUS_MAP[detail.status]?.text || detail.status}
                  </Tag>
                  {canActSelected ? (
                    <Button
                      type="link"
                      size="small"
                      className="!px-1"
                      onClick={() => setAiOpen(true)}
                    >
                      去审批
                    </Button>
                  ) : null}
                </div>
              ) : (
                <span className="text-[11px] text-slate-400">点击上方列表选择单据</span>
              )}
            </div>

            <div className="flex-1 min-h-0 overflow-auto px-4 py-3">
              {!selectedId ? (
                <div className="h-full flex items-center justify-center">
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="请选择一条审批查看详情" />
                </div>
              ) : detailQuery.isLoading ? (
                <div className="h-full flex items-center justify-center">
                  <Spin />
                </div>
              ) : detail ? (
                <div className="h-full flex flex-col gap-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="text-[16px] font-semibold text-slate-800 truncate">
                        {detail.title}
                      </div>
                      <div className="mt-1 text-[12px] text-slate-500">
                        {detail.applicant} · {detail.department}
                        <span className="mx-1.5 text-slate-300">|</span>
                        节点：{detail.current_node}
                        <span className="mx-1.5 text-slate-300">|</span>
                        {dayjs(detail.submitted_at).format("YYYY-MM-DD HH:mm")}
                      </div>
                    </div>
                  </div>

                  <div className="rounded-xl border border-[#e8edf5] bg-[#f8fafc] px-3 py-2.5">
                    <Steps
                      size="small"
                      items={(detail.nodes || []).map((n) => ({
                        title: n.name,
                        status:
                          n.status === "done"
                            ? "finish"
                            : n.status === "current"
                              ? "process"
                              : n.status === "rejected"
                                ? "error"
                                : "wait"
                      }))}
                    />
                  </div>

                  <div className="grid grid-cols-2 lg:grid-cols-3 gap-x-4 gap-y-2 text-[12px]">
                    {Object.entries(detail.detail || {}).map(([k, v]) => (
                      <div key={k} className="min-w-0">
                        <div className="text-slate-400 mb-0.5">{k}</div>
                        <div className="text-slate-700 font-medium truncate">{String(v)}</div>
                      </div>
                    ))}
                    <div className="min-w-0 col-span-2 lg:col-span-3">
                      <div className="text-slate-400 mb-0.5">说明</div>
                      <div className="text-slate-700 leading-relaxed">{detail.content || "—"}</div>
                    </div>
                  </div>

                  {detail.attachments?.length > 0 ? (
                    <div className="flex flex-wrap gap-2">
                      {detail.attachments.map((a) => (
                        <div
                          key={a.name}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-[#dbe7ff] bg-[#f5f8ff] px-2.5 py-1.5 text-[12px] text-slate-700"
                        >
                          <FileTextOutlined className="text-[#246BFE]" />
                          <span>{a.name}</span>
                          <span className="text-slate-400">{a.size}</span>
                        </div>
                      ))}
                    </div>
                  ) : null}

                  {detail.comment ? (
                    <div className="rounded-xl border border-[#e8edf5] bg-white px-3 py-2 text-[12px] text-slate-600">
                      <span className="text-slate-400">最近审批意见：</span>
                      {detail.comment}
                    </div>
                  ) : null}
                </div>
              ) : (
                <Empty description="详情加载失败" />
              )}
            </div>
          </div>
        </div>
      </div>

      {aiOpen && (
        <aside className="w-[300px] shrink-0 border-l border-[#e8edf5] bg-white flex flex-col">
          <div className="h-12 px-4 border-b border-[#e8edf5] flex items-center font-semibold">
            AI 审批助手
          </div>
          <div className="flex-1 overflow-auto p-4 space-y-3">
            <div className="rounded-xl border border-[#e8edf5] p-3 bg-[#f8fafc]">
              <div className="text-[13px] font-medium mb-2">材料完整性检查</div>
              <div className="space-y-1.5 text-[12px] text-slate-600">
                {(aiSuggest?.checks?.length
                  ? aiSuggest.checks
                  : [
                      { item: "请假申请表", status: "pass", message: "待生成" },
                      { item: "行程安排", status: "pass", message: "待生成" },
                      { item: "假期余额证明", status: "pass", message: "待生成" }
                    ]
                ).map((x) => (
                  <div key={x.item} className="flex items-center gap-1.5">
                    {x.status === "missing" ? (
                      <WarningOutlined className="text-amber-500" />
                    ) : (
                      <CheckCircleOutlined className="text-emerald-500" />
                    )}{" "}
                    {x.item} · {x.message}
                  </div>
                ))}
              </div>
            </div>
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-[12px] text-amber-800">
              <WarningOutlined className="mr-1" />
              风险提示：
              {(aiSuggest?.risks || ["点击下方按钮生成 AI 审批建议"]).join("；")}
            </div>
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-[12px] text-emerald-800">
              智能建议：
              {aiSuggest
                ? `${aiSuggest.recommendation || "-"}（置信度 ${Math.round((aiSuggest.confidence || 0) * 100)}%）· ${aiSuggest.comment || ""}`
                : "尚未生成，点击下方按钮基于制度检索生成建议"}
              {aiSuggest?.mode ? (
                <div className="mt-1 text-[11px] opacity-70">引擎：{aiSuggest.mode}</div>
              ) : null}
            </div>
            {aiSuggest?.policy_refs?.length ? (
              <div className="rounded-xl border border-[#c9dbff] bg-[#f8fbff] p-3 text-[12px] text-slate-700">
                <div className="font-medium text-[#246BFE] mb-1.5">制度依据</div>
                <ul className="space-y-1.5 list-disc pl-4 text-slate-600">
                  {aiSuggest.policy_refs.map((ref) => (
                    <li key={ref}>{ref}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            <Button
              block
              type="primary"
              disabled={!selectedId || aiBusy}
              loading={aiBusy}
              onClick={() => selectedId && aiMut.mutate()}
            >
              {aiBusy ? "正在生成…" : "生成 AI 审批建议"}
            </Button>
            {aiBusy || aiProgress > 0 ? (
              <div className="-mt-1">
                <Progress
                  percent={Math.round(aiProgress)}
                  size="small"
                  status={aiBusy ? "active" : "success"}
                  strokeColor="#246BFE"
                />
                <div className="text-[11px] text-slate-400 -mt-1">
                  {aiProgressLabel(aiProgress)}
                </div>
              </div>
            ) : null}
            <div data-coach="oa-actions" className="flex gap-2">
              <Button
                type={pendingAction === "approve" ? "primary" : "default"}
                block
                disabled={!canActSelected}
                onClick={() => setPendingAction("approve")}
              >
                同意
              </Button>
              <Button
                danger={pendingAction === "reject"}
                type={pendingAction === "reject" ? "primary" : "default"}
                block
                disabled={!canActSelected}
                onClick={() => setPendingAction("reject")}
              >
                驳回
              </Button>
              <Button
                type={pendingAction === "transfer" ? "primary" : "default"}
                block
                disabled={!canActSelected}
                onClick={() => setPendingAction("transfer")}
              >
                转交
              </Button>
            </div>
            {!canApproveAny ? (
              <div className="rounded-xl border border-[#e8edf5] bg-[#f8fafc] p-3 text-[12px] text-slate-500">
                当前为员工身份，仅可发起与查看自己的申请；审批请切换部门经理 / HR / 财务 / 管理员登录。
              </div>
            ) : null}
            {canApproveAny && detail && !canActSelected && detail.status === "pending" ? (
              <div className="rounded-xl border border-amber-100 bg-amber-50 p-3 text-[12px] text-amber-800">
                该单当前节点为「{detail.current_node}」，不在你的审批职责内。
              </div>
            ) : null}
            {pendingAction === "transfer" ? (
              <Select
                className="w-full"
                value={transferTo}
                onChange={setTransferTo}
                options={TRANSFER_OPTIONS.map((v) => ({ value: v, label: v }))}
                placeholder="选择转交对象"
                disabled={!canActSelected}
              />
            ) : null}
            <Input.TextArea
              rows={3}
              placeholder={
                pendingAction === "reject"
                  ? "驳回意见（必填）"
                  : pendingAction === "transfer"
                    ? "转交说明（必填）"
                    : "审批意见（可先点「生成 AI 审批建议」自动填充）"
              }
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              disabled={!canActSelected}
            />
            <Button
              type="primary"
              block
              disabled={!canActSelected}
              loading={actMutation.isPending}
              onClick={submitApproval}
            >
              提交审批
              {pendingAction === "approve"
                ? "（同意）"
                : pendingAction === "reject"
                  ? "（驳回）"
                  : "（转交）"}
            </Button>
          </div>
        </aside>
      )}

      <Modal
        title={creatingType ? `发起${creatingType.title}` : "发起审批"}
        open={createOpen}
        onCancel={() => {
          setCreateOpen(false);
          setCreatingType(null);
          setAttachNames([]);
        }}
        footer={[
          <Button
            key="cancel"
            onClick={() => {
              setCreateOpen(false);
              setCreatingType(null);
              setAttachNames([]);
            }}
          >
            取消
          </Button>,
          <Button
            key="draft"
            loading={createMutation.isPending}
            onClick={() => submitCreate(true)}
          >
            保存草稿
          </Button>,
          <Button
            key="ok"
            type="primary"
            loading={createMutation.isPending}
            onClick={() => submitCreate(false)}
          >
            提交申请
          </Button>
        ]}
        destroyOnHidden
        width={520}
      >
        <Form form={form} layout="vertical" className="mt-3">
          <Form.Item name="title" label="流程标题" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="content" label="申请说明" rules={[{ required: true }]}>
            <Input.TextArea rows={2} />
          </Form.Item>
          {detailFields}
          {creatingType ? (
            <Form.Item label="随附材料（可取消勾选）">
              <Checkbox.Group
                className="flex flex-col gap-1"
                value={attachNames}
                onChange={(v) => setAttachNames(v as string[])}
                options={defaultAttachments(creatingType.type).map((a) => ({
                  value: a.name,
                  label: `${a.name}（${a.size}）`
                }))}
              />
              <div className="text-[11px] text-slate-400 mt-1">
                AI 审批会校验材料是否齐全；演示环境为元数据清单，非真实上传。
              </div>
            </Form.Item>
          ) : null}
        </Form>
      </Modal>
    </div>
  );
}
