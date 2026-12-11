import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button, Space, Table, Tag, Typography, message } from "antd";
import type { ColumnsType } from "antd/es/table";
import { ClusterOutlined, MailOutlined, ReloadOutlined } from "@ant-design/icons";
import { fetchAdjudicateRuns } from "../../services/adjudicate";
import MultiAgentHistoryPanel from "./MultiAgentHistoryPanel";

type AdjudicateItem = {
  task_id: string;
  run_id: string;
  task: string;
  status: string;
  has_inquiry: boolean;
  risk_count: number;
  draft_email_id?: number | null;
  created_at?: string | null;
};

function formatTime(iso?: string | null) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

type Props = {
  refreshKey?: number;
  onStartCollab?: () => void;
};

export default function MultiAgentWorkbench({ refreshKey = 0, onStartCollab }: Props) {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const [items, setItems] = useState<AdjudicateItem[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchAdjudicateRuns(20);
      setItems(res.data?.items ?? []);
    } catch {
      message.error("加载待裁决任务失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const columns: ColumnsType<AdjudicateItem> = [
    {
      title: "任务",
      dataIndex: "task",
      render: (task: string, row) => (
        <div>
          <div className="font-medium text-slate-800 line-clamp-2">{task || "（无标题）"}</div>
          <div className="text-xs text-slate-400">{row.task_id.slice(0, 16)}…</div>
        </div>
      )
    },
    {
      title: "类型",
      key: "kind",
      width: 110,
      render: (_, row) =>
        row.has_inquiry ? <Tag color="blue">询价综合</Tag> : <Tag>协同结果</Tag>
    },
    {
      title: "风险点",
      dataIndex: "risk_count",
      width: 80
    },
    {
      title: "时间",
      dataIndex: "created_at",
      width: 170,
      render: formatTime
    },
    {
      title: "操作",
      key: "actions",
      width: 200,
      render: (_, row) => (
        <Space size="small">
          <Button
            size="small"
            type="primary"
            onClick={() => {
              navigate("/m/adjudicate");
            }}
          >
            去裁决
          </Button>
          {row.draft_email_id ? (
            <Button
              size="small"
              icon={<MailOutlined />}
              onClick={() => navigate(`/email?folder=drafts&id=${row.draft_email_id}`)}
            >
              草稿
            </Button>
          ) : null}
        </Space>
      )
    }
  ];

  return (
    <div className="flex-1 min-h-0 overflow-y-auto space-y-4">
      <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <Typography.Title level={5} className="!mb-0">
            最近结果 · 待裁决
          </Typography.Title>
          <div className="text-xs text-slate-400 mt-1">
            日常看协同产出与询价综合稿；拓扑图在「发起协同」里
          </div>
        </div>
        <Space>
          <Button icon={<ReloadOutlined />} loading={loading} onClick={() => void load()}>
            刷新
          </Button>
          <Button type="primary" icon={<ClusterOutlined />} onClick={onStartCollab}>
            发起协同
          </Button>
          <a href="/m/adjudicate" className="text-xs text-[#1d4ed8] hover:underline px-1">
            移动裁决台
          </a>
        </Space>
      </div>

      <div className="rounded-xl border border-blue-100 bg-blue-50/30 px-4 py-3">
        <div className="text-sm font-semibold text-slate-800 mb-2">
          待确认 / 可裁决 · {items.length}
        </div>
        <Table
          rowKey="task_id"
          size="small"
          loading={loading}
          columns={columns}
          dataSource={items}
          pagination={false}
          locale={{ emptyText: "暂无协同结果。可点「发起协同」跑一条询价或邮件任务。" }}
        />
      </div>

      <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 min-h-[280px]">
        <div className="text-sm font-semibold text-slate-800 mb-2">执行历史</div>
        <MultiAgentHistoryPanel refreshKey={refreshKey} />
      </div>
    </div>
  );
}
