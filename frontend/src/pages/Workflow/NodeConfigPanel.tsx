import {
  Button,
  Form,
  Input,
  InputNumber,
  Radio,
  Select,
  Space,
  Switch,
  Tabs,
  Tag,
  Typography,
  message
} from "antd";
import { CopyOutlined, DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import type { Node } from "@xyflow/react";
import { NODE_COLOR_MAP, NODE_LIBRARY } from "./constants";
import type { WorkflowNodeConfig, WorkflowNodeData, WorkflowNodeType } from "./types";

interface NodeConfigPanelProps {
  selectedNode: Node<WorkflowNodeData> | null;
  onChange: (nodeId: string, patch: Partial<WorkflowNodeData>) => void;
  onDelete: (nodeId: string) => void;
}

const REVIEWER_OPTIONS = ["张三", "李四", "王五", "赵六", "Admin"];

function typeLabel(type: WorkflowNodeType) {
  return NODE_LIBRARY.find((item) => item.type === type)?.label ?? type;
}

export default function NodeConfigPanel({ selectedNode, onChange, onDelete }: NodeConfigPanelProps) {
  if (!selectedNode) {
    return (
      <aside className="w-[320px] shrink-0 border-l border-slate-200 bg-white p-4">
        <div className="text-sm font-semibold text-slate-800 mb-2">节点配置</div>
        <Typography.Text type="secondary" className="text-xs">
          选中画布中的节点后，可在此编辑基础配置与高级参数。修改会立即写入画布，再点顶部「保存」。
        </Typography.Text>
      </aside>
    );
  }

  const data = selectedNode.data;
  const config = data.config ?? {};
  const color = NODE_COLOR_MAP[data.nodeType] ?? "#64748b";
  const variables = Array.isArray(config.variables)
    ? (config.variables as string[])
    : [];

  const updateConfig = (key: string, value: string | number | boolean | string[] | undefined) => {
    const next: WorkflowNodeConfig = { ...config };
    if (value === undefined) delete next[key];
    else next[key] = value;
    onChange(selectedNode.id, { config: next });
  };

  const copyNodeId = async () => {
    try {
      await navigator.clipboard.writeText(selectedNode.id);
      message.success("已复制节点 ID");
    } catch {
      message.warning("复制失败，请手动选择");
    }
  };

  const addVariable = () => {
    const name = `var_${variables.length + 1}`;
    updateConfig("variables", [...variables, name]);
  };

  const basicForm = (
    <Form layout="vertical" size="small" className="px-1">
      <Form.Item label="节点名称" required>
        <Input
          value={data.label}
          onChange={(e) => onChange(selectedNode.id, { label: e.target.value })}
          placeholder="请输入节点名称"
        />
      </Form.Item>

      <Form.Item label="节点描述">
        <Input.TextArea
          rows={3}
          value={data.description ?? ""}
          onChange={(e) => onChange(selectedNode.id, { description: e.target.value })}
          placeholder="说明该节点在流程中的作用"
        />
      </Form.Item>

      {data.nodeType === "trigger" && (
        <>
          <Form.Item label="触发来源">
            <Select
              value={String(config.source ?? "inbox")}
              onChange={(value) => updateConfig("source", value)}
              options={[
                { value: "inbox", label: "收件箱新邮件" },
                { value: "manual", label: "手动触发" },
                { value: "schedule", label: "定时触发" },
                { value: "webhook", label: "Webhook" }
              ]}
            />
          </Form.Item>
          <Form.Item label="仅未读邮件">
            <Switch
              checked={Boolean(config.unread_only ?? true)}
              onChange={(checked) => updateConfig("unread_only", checked)}
            />
          </Form.Item>
          <Form.Item label="邮件 ID（可选）" extra="填写后优先处理该封；留空则自动取收件箱第一封">
            <InputNumber
              className="!w-full"
              min={1}
              value={config.email_id != null ? Number(config.email_id) : undefined}
              onChange={(value) => updateConfig("email_id", value ?? undefined)}
              placeholder="例如 1"
            />
          </Form.Item>
        </>
      )}

      {data.nodeType === "email_recognize" && (
        <>
          <Form.Item label="提取附件">
            <Switch
              checked={Boolean(config.extract_attachments ?? true)}
              onChange={(checked) => updateConfig("extract_attachments", checked)}
            />
          </Form.Item>
          <Form.Item label="识别字段">
            <Select
              mode="multiple"
              value={
                Array.isArray(config.fields)
                  ? (config.fields as string[])
                  : ["subject", "body", "sender"]
              }
              onChange={(value) => updateConfig("fields", value)}
              options={[
                { value: "subject", label: "主题" },
                { value: "body", label: "正文" },
                { value: "sender", label: "发件人" },
                { value: "cc", label: "抄送" },
                { value: "attachments", label: "附件列表" }
              ]}
            />
          </Form.Item>
        </>
      )}

      {data.nodeType === "rag_search" && (
        <>
          <Form.Item label="召回数量 Top K">
            <InputNumber
              min={1}
              max={20}
              className="w-full"
              value={Number(config.top_k ?? 5)}
              onChange={(value) => updateConfig("top_k", value ?? 5)}
            />
          </Form.Item>
          <Form.Item label="知识库范围" extra="按知识库名称/分类匹配；也可在高级里填 knowledge_base_id">
            <Select
              value={String(config.kb_scope ?? "default")}
              onChange={(value) => updateConfig("kb_scope", value)}
              options={[
                { value: "default", label: "默认知识库" },
                { value: "faq", label: "FAQ 知识库" },
                { value: "policy", label: "制度规范库" },
                { value: "pricing", label: "产品报价库" }
              ]}
            />
          </Form.Item>
          <Form.Item
            label="相似度阈值"
            extra="只保留 score ≥ 阈值的片段；对接真实 POST /rag/search"
          >
            <InputNumber
              min={0}
              max={1}
              step={0.05}
              className="w-full"
              value={Number(config.score_threshold ?? 0.6)}
              onChange={(value) => updateConfig("score_threshold", value ?? 0.6)}
            />
          </Form.Item>
          <Form.Item label="知识库 ID（可选）" extra="填写后优先于「知识库范围」">
            <Input
              value={String(config.knowledge_base_id ?? "")}
              onChange={(e) => updateConfig("knowledge_base_id", e.target.value || undefined)}
              placeholder="留空则按范围自动匹配"
            />
          </Form.Item>
        </>
      )}

      {data.nodeType === "rag_optimize" && (
        <>
          <Form.Item label="重排策略">
            <Select
              value={String(config.rerank ?? "relevance")}
              onChange={(value) => updateConfig("rerank", value)}
              options={[
                { value: "relevance", label: "相关性优先" },
                { value: "recency", label: "时效优先" },
                { value: "hybrid", label: "混合重排" }
              ]}
            />
          </Form.Item>
          <Form.Item label="保留条数">
            <InputNumber
              min={1}
              max={10}
              className="w-full"
              value={Number(config.keep_n ?? 3)}
              onChange={(value) => updateConfig("keep_n", value ?? 3)}
            />
          </Form.Item>
        </>
      )}

      {data.nodeType === "ai_generate" && (
        <>
          <Form.Item label="语气风格">
            <Select
              value={String(config.tone ?? "professional")}
              onChange={(value) => updateConfig("tone", value)}
              options={[
                { value: "professional", label: "专业正式" },
                { value: "friendly", label: "友好亲切" },
                { value: "concise", label: "简洁直接" }
              ]}
            />
          </Form.Item>
          <Form.Item label="最大字数">
            <InputNumber
              min={50}
              max={2000}
              className="w-full"
              value={Number(config.max_chars ?? 500)}
              onChange={(value) => updateConfig("max_chars", value ?? 500)}
            />
          </Form.Item>
          <Form.Item label="提示词补充">
            <Input.TextArea
              rows={3}
              value={String(config.prompt_hint ?? "")}
              onChange={(e) => updateConfig("prompt_hint", e.target.value)}
              placeholder="例如：回复需包含工单号与处理时限"
            />
          </Form.Item>
        </>
      )}

      {data.nodeType === "human_review" && (
        <>
          <Form.Item label="审核人配置" required>
            <Radio.Group
              value={String(config.reviewer_mode ?? "fixed")}
              onChange={(e) => updateConfig("reviewer_mode", e.target.value)}
              className="mb-2"
            >
              <Radio value="fixed">指定人员</Radio>
              <Radio value="dynamic">动态分配</Radio>
            </Radio.Group>
            <Select
              mode="multiple"
              className="w-full"
              placeholder="选择审核人"
              value={
                Array.isArray(config.reviewers)
                  ? (config.reviewers as string[])
                  : ["张三", "李四"]
              }
              onChange={(value) => updateConfig("reviewers", value)}
              options={REVIEWER_OPTIONS.map((name) => ({ value: name, label: name }))}
              disabled={String(config.reviewer_mode ?? "fixed") === "dynamic"}
            />
            {String(config.reviewer_mode) === "dynamic" && (
              <div className="text-[11px] text-slate-400 mt-1">
                动态分配将按在线状态与负载轮询（演示配置，待权限模块对接）
              </div>
            )}
          </Form.Item>

          <Form.Item
            label="超时时间"
            extra="超时未处理将自动进入驳回分支"
          >
            <Space.Compact className="w-full">
              <InputNumber
                min={1}
                max={720}
                className="!w-[60%]"
                value={Number(config.timeout_hours ?? 24)}
                onChange={(value) => updateConfig("timeout_hours", value ?? 24)}
              />
              <Select
                className="!w-[40%]"
                value={String(config.timeout_unit ?? "hours")}
                onChange={(value) => updateConfig("timeout_unit", value)}
                options={[
                  { value: "minutes", label: "分钟" },
                  { value: "hours", label: "小时" },
                  { value: "days", label: "天" }
                ]}
              />
            </Space.Compact>
          </Form.Item>

          <Form.Item label="超时策略">
            <Select
              value={String(config.on_timeout ?? "reject")}
              onChange={(value) => updateConfig("on_timeout", value)}
              options={[
                { value: "reject", label: "自动驳回" },
                { value: "approve", label: "自动通过" },
                { value: "escalate", label: "升级通知" }
              ]}
            />
          </Form.Item>

          <Form.Item label="驳回原因必填">
            <Switch
              checked={Boolean(config.require_reason ?? true)}
              onChange={(checked) => updateConfig("require_reason", checked)}
            />
          </Form.Item>
          <div className="text-[11px] text-slate-400 -mt-2 mb-2">
            运行到此节点会暂停，弹窗中可修改回复草稿后通过或驳回（非 OA 审批）
          </div>
        </>
      )}

      {data.nodeType === "condition" && (
        <>
          <Form.Item label="判断字段">
            <Input
              value={String(config.field ?? "review")}
              onChange={(e) => updateConfig("field", e.target.value)}
              placeholder="例如 review / score"
            />
          </Form.Item>
          <Form.Item label="默认分支">
            <Select
              value={String(config.default_branch ?? "通过")}
              onChange={(value) => updateConfig("default_branch", value)}
              options={[
                { value: "通过", label: "通过" },
                { value: "驳回", label: "驳回" }
              ]}
            />
          </Form.Item>
        </>
      )}

      {data.nodeType === "delay" && (
        <Form.Item label="等待时长（秒）">
          <InputNumber
            min={1}
            max={86400}
            className="w-full"
            value={Number(config.delay_seconds ?? 60)}
            onChange={(value) => updateConfig("delay_seconds", value ?? 60)}
          />
        </Form.Item>
      )}

      {data.nodeType === "auto_send" && (
        <>
          <Form.Item label="发送账户">
            <Select
              value={String(config.account ?? "default")}
              onChange={(value) => updateConfig("account", value)}
              options={[
                { value: "default", label: "默认发件邮箱" },
                { value: "support", label: "客服邮箱" }
              ]}
            />
          </Form.Item>
          <Form.Item label="发送前再次确认">
            <Switch
              checked={Boolean(config.confirm_before_send)}
              onChange={(checked) => updateConfig("confirm_before_send", checked)}
            />
          </Form.Item>
        </>
      )}

      {data.nodeType === "archive" && (
        <Form.Item label="归档位置">
          <Select
            value={String(config.archive_to ?? "processed")}
            onChange={(value) => updateConfig("archive_to", value)}
            options={[
              { value: "processed", label: "已处理" },
              { value: "rejected", label: "已驳回" },
              { value: "spam", label: "垃圾箱" }
            ]}
          />
        </Form.Item>
      )}

      <Form.Item label="节点变量">
        <div className="space-y-2">
          {variables.length === 0 && (
            <div className="text-[11px] text-slate-400">暂无变量，可添加供下游节点引用</div>
          )}
          <div className="flex flex-wrap gap-1">
            {variables.map((item) => (
              <Tag
                key={item}
                closable
                onClose={() =>
                  updateConfig(
                    "variables",
                    variables.filter((name) => name !== item)
                  )
                }
              >
                {item}
              </Tag>
            ))}
          </div>
          <Button type="link" size="small" className="!px-0" icon={<PlusOutlined />} onClick={addVariable}>
            添加变量
          </Button>
        </div>
      </Form.Item>
    </Form>
  );

  const advancedForm = (
    <Form layout="vertical" size="small" className="px-1">
      <Form.Item label="失败时重试次数">
        <InputNumber
          min={0}
          max={5}
          className="w-full"
          value={Number(config.retry_count ?? 0)}
          onChange={(value) => updateConfig("retry_count", value ?? 0)}
        />
      </Form.Item>
      <Form.Item label="失败后跳过本节点">
        <Switch
          checked={Boolean(config.skip_on_error)}
          onChange={(checked) => updateConfig("skip_on_error", checked)}
        />
      </Form.Item>
      <Form.Item label="执行超时（秒）">
        <InputNumber
          min={5}
          max={600}
          className="w-full"
          value={Number(config.exec_timeout_sec ?? 60)}
          onChange={(value) => updateConfig("exec_timeout_sec", value ?? 60)}
        />
      </Form.Item>
      <Form.Item label="备注（仅配置可见）">
        <Input.TextArea
          rows={3}
          value={String(config.admin_note ?? "")}
          onChange={(e) => updateConfig("admin_note", e.target.value)}
          placeholder="给维护人员看的说明"
        />
      </Form.Item>
      <Form.Item label="节点类型">
        <Input value={`${typeLabel(data.nodeType)} (${data.nodeType})`} disabled />
      </Form.Item>
    </Form>
  );

  return (
    <aside className="w-[320px] shrink-0 border-l border-slate-200 bg-white overflow-auto flex flex-col">
      <div className="px-4 py-3 border-b border-slate-100 flex items-start justify-between gap-2 shrink-0">
        <div className="min-w-0">
          <div className="text-sm font-semibold text-slate-800">节点配置</div>
          <div className="mt-2 flex items-center gap-2 min-w-0">
            <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ backgroundColor: color }} />
            <span className="text-sm text-slate-700 truncate">{data.label}</span>
            <Tag className="!m-0 shrink-0">{typeLabel(data.nodeType)}</Tag>
          </div>
        </div>
        <Button
          danger
          type="text"
          icon={<DeleteOutlined />}
          onClick={() => onDelete(selectedNode.id)}
        />
      </div>

      <div className="flex-1 px-3 pt-1">
        <Tabs
          size="small"
          items={[
            { key: "basic", label: "基础配置", children: basicForm },
            { key: "advanced", label: "高级配置", children: advancedForm }
          ]}
        />
      </div>

      <div className="px-4 py-3 border-t border-slate-100 flex items-center justify-between text-[11px] text-slate-400 shrink-0">
        <span className="truncate mr-2">节点 ID：{selectedNode.id}</span>
        <Button type="text" size="small" icon={<CopyOutlined />} onClick={() => void copyNodeId()} />
      </div>
    </aside>
  );
}
