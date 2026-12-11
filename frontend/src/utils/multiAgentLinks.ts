import type { ExpectedOutputItem } from "../services/agents";

function ragQueryFromTask(task: string): string {
  const text = task.trim();
  if (!text) return "公司制度";
  if (text.includes("制度")) return "公司制度";
  if (text.includes("报价") || text.toUpperCase().includes("FAQ")) return "产品报价";
  return text.slice(0, 48);
}

/** 与后端 graph._agent_view_link 保持一致的前端兜底 */
export function agentViewLink(
  agentId: string | undefined,
  task: string,
  fileId: string
): { view_path: string; view_label: string } | null {
  if (!agentId) return null;
  const q = encodeURIComponent(ragQueryFromTask(task));
  const fid = encodeURIComponent(fileId || "");
  const map: Record<string, { view_path: string; view_label: string }> = {
    email_agent: { view_path: "/email?from=multi-agent", view_label: "去邮件 Agent" },
    rag_agent: {
      view_path: `/rag?from=multi-agent&tab=search&q=${q}`,
      view_label: "去知识库检索"
    },
    excel_agent: {
      view_path: `/excel?from=multi-agent&file_id=${fid}`,
      view_label: "去 Excel Agent"
    },
    ppt_agent: { view_path: "/ppt?from=multi-agent", view_label: "去 PPT Agent" },
    calendar_agent: { view_path: "/calendar?from=multi-agent", view_label: "去日程管理" },
    browser_agent: { view_path: "/browser-agent?from=multi-agent", view_label: "去浏览器 Agent" }
  };
  return map[agentId] ?? null;
}

export function enrichExpectedOutputs(
  items: ExpectedOutputItem[],
  task: string,
  fileId: string
): ExpectedOutputItem[] {
  return items.map((item) => {
    const fallback = agentViewLink(item.agent_id, task, fileId);
    const view_path = item.view_path || fallback?.view_path;
    const view_label = item.view_label || fallback?.view_label;
    const meta =
      item.meta === "mock 结果"
        ? "协同已完成 · 请在功能页查看真实结果"
        : item.meta;
    if (!view_path) return { ...item, meta };
    return { ...item, meta, view_path, view_label };
  });
}
