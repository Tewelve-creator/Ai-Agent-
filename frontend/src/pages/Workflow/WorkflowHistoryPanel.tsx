import { useCallback, useEffect, useState } from "react";
import { Button, Modal, Table, Tag, Typography, message } from "antd";
import type { ColumnsType } from "antd/es/table";
import {
  fetchWorkflowRunDetail,
  fetchWorkflowRunHistory,
  type WorkflowRunHistoryItem
} from "../../services/workflow";

const STATUS_COLOR: Record<string, string> = {
  success: "green",
  failed: "red",
  waiting_human: "gold",
  running: "blue",
  queued: "default"
};

function formatTime(iso?: string | null) {
  if (!iso) return "—";
  try {
    const raw = String(iso).trim();
    const normalized =
      /Z$|[+-]\d{2}:?\d{2}$/.test(raw) ? raw : raw.replace(" ", "T") + "Z";
    return new Date(normalized).toLocaleString("zh-CN", {
      hour12: false,
      timeZone: "Asia/Shanghai"
    });
  } catch {
    return iso;
  }
}

type Props = {
  workflowId: string | null;
  refreshKey?: number;
};

export default function WorkflowHistoryPanel({ workflowId, refreshKey = 0 }: Props) {
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{
    items: WorkflowRunHistoryItem[];
    total: number;
    stats: { total_runs: number; success_runs: number; success_rate: number };
  }>({ items: [], total: 0, stats: { total_runs: 0, success_runs: 0, success_rate: 0 } });
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLogs, setDetailLogs] = useState<Array<{ time?: string; level?: string; message?: string }>>(
    []
  );
  const [detailTitle, setDetailTitle] = useState("");

  const load = useCallback(async () => {
    if (!workflowId) return;
    setLoading(true);
    try {
      const res = await fetchWorkflowRunHistory(workflowId, page, 20);
      const payload = res.data;
      setData({
        items: payload.items ?? [],
        total: payload.total ?? 0,
        stats: payload.stats ?? { total_runs: 0, success_runs: 0, success_rate: 0 }
      });
    } catch {
      message.error("加载执行历史失败");
    } finally {
      setLoading(false);
    }
  }, [workflowId, page]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const openDetail = async (row: WorkflowRunHistoryItem) => {
    try {
      const res = await fetchWorkflowRunDetail(row.task_id);
      const logs = res.data?.logs;
      setDetailLogs(Array.isArray(logs) ? logs : []);
      setDetailTitle(`${row.name} · ${row.task_id}`);
      setDetailOpen(true);
    } catch {
      message.error("加载运行详情失败");
    }
  };

  const columns: ColumnsType<WorkflowRunHistoryItem> = [
    {
      title: "任务 ID",
      dataIndex: "task_id",
      width: 140,
      ellipsis: true
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 110,
      render: (status: string, row) => (
        <Tag color={STATUS_COLOR[status] ?? "default"}>
          {status}
          {row.review_decision ? ` / ${row.review_decision}` : ""}
        </Tag>
      )
    },
    {
      title: "日志条数",
      dataIndex: "log_count",
      width: 90
    },
    {
      title: "开始时间",
      dataIndex: "started_at",
      width: 170,
      render: (v) => formatTime(v)
    },
    {
      title: "结束时间",
      dataIndex: "finished_at",
      width: 170,
      render: (v) => formatTime(v)
    },
    {
      title: "操作",
      width: 90,
      render: (_, row) => (
        <Button type="link" size="small" onClick={() => void openDetail(row)}>
          日志
        </Button>
      )
    }
  ];

  if (!workflowId) {
    return (
      <div className="min-h-[400px] rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
        请先保存工作流后再查看执行历史。
      </div>
    );
  }

  const ratePct = Math.round((data.stats.success_rate || 0) * 100);

  return (
    <div className="min-h-[400px] rounded-xl border border-slate-200 bg-white p-4">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <Typography.Text className="text-slate-600 text-sm">
          共 {data.stats.total_runs} 次运行 · 成功 {data.stats.success_runs} 次 · 成功率{" "}
          {ratePct}%
        </Typography.Text>
        <Button size="small" onClick={() => void load()} loading={loading}>
          刷新
        </Button>
      </div>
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
                [{item.time}] {item.message}
              </div>
            ))
          )}
        </div>
      </Modal>
    </div>
  );
}
