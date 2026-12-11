import { useCallback, useEffect, useState } from "react";
import { Button, Modal, Table, Tag, Typography, message } from "antd";
import type { ColumnsType } from "antd/es/table";
import {
  fetchAgentRunDetail,
  fetchAgentRunHistory,
  type AgentRunHistoryItem
} from "../../services/agents";

const STATUS_COLOR: Record<string, string> = {
  success: "green",
  failed: "red",
  running: "blue"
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
};

export default function MultiAgentHistoryPanel({ refreshKey = 0 }: Props) {
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{ items: AgentRunHistoryItem[]; total: number }>({
    items: [],
    total: 0
  });
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLogs, setDetailLogs] = useState<Array<{ time?: string; level?: string; message?: string; agent?: string }>>(
    []
  );
  const [detailTitle, setDetailTitle] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchAgentRunHistory(page, 20);
      setData({ items: res.data.items ?? [], total: res.data.total ?? 0 });
    } catch {
      message.error("加载协同历史失败");
    } finally {
      setLoading(false);
    }
  }, [page]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const openDetail = async (row: AgentRunHistoryItem) => {
    try {
      const res = await fetchAgentRunDetail(row.task_id);
      const logs = res.data?.logs;
      setDetailLogs(Array.isArray(logs) ? logs : []);
      setDetailTitle(row.task.length > 48 ? `${row.task.slice(0, 48)}…` : row.task);
      setDetailOpen(true);
    } catch {
      message.error("加载运行详情失败");
    }
  };

  const columns: ColumnsType<AgentRunHistoryItem> = [
    {
      title: "任务",
      dataIndex: "task",
      ellipsis: true
    },
    {
      title: "规划",
      dataIndex: "planner_source",
      width: 80,
      render: (v: string) => (
        <Tag color={v === "llm" ? "purple" : "default"}>{v === "llm" ? "LLM" : "规则"}</Tag>
      )
    },
    {
      title: "Agent",
      dataIndex: "agent_names",
      width: 180,
      ellipsis: true,
      render: (names: string[]) => (names?.length ? names.join("、") : "—")
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 90,
      render: (status: string) => <Tag color={STATUS_COLOR[status] ?? "default"}>{status}</Tag>
    },
    {
      title: "时间",
      dataIndex: "created_at",
      width: 170,
      render: (v) => formatTime(v)
    },
    {
      title: "操作",
      width: 80,
      render: (_, row) => (
        <Button type="link" size="small" onClick={() => void openDetail(row)}>
          日志
        </Button>
      )
    }
  ];

  return (
    <div className="h-full min-h-0 rounded-xl border border-slate-200 bg-white p-4 flex flex-col">
      <div className="mb-3 flex items-center justify-between gap-2 shrink-0">
        <Typography.Text className="text-slate-600 text-sm">共 {data.total} 次协同运行</Typography.Text>
        <Button size="small" onClick={() => void load()} loading={loading}>
          刷新
        </Button>
      </div>
      <div className="flex-1 min-h-0 overflow-auto">
        <Table
          rowKey="run_id"
          size="small"
          loading={loading}
          columns={columns}
          dataSource={data.items}
          pagination={{
            current: page,
            pageSize: 20,
            total: data.total,
            onChange: setPage,
            showSizeChanger: false
          }}
        />
      </div>
      <Modal
        title={detailTitle}
        open={detailOpen}
        onCancel={() => setDetailOpen(false)}
        footer={null}
        width={720}
      >
        <div className="max-h-[60vh] overflow-auto font-mono text-xs space-y-1">
          {detailLogs.length === 0 ? (
            <Typography.Text type="secondary">暂无结构化日志</Typography.Text>
          ) : (
            detailLogs.map((item, i) => (
              <div
                key={`${item.time}-${i}`}
                className={
                  item.level === "error"
                    ? "text-red-600"
                    : item.level === "warning"
                      ? "text-amber-700"
                      : "text-slate-700"
                }
              >
                [{item.time}]{item.agent ? ` (${item.agent})` : ""} {item.message}
              </div>
            ))
          )}
        </div>
      </Modal>
    </div>
  );
}
