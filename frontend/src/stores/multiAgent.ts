import { create } from "zustand";
import type {
  CollaborationTopology,
  ExpectedOutputItem,
  MockAgentCard,
  MultiAgentLogItem,
  MultiAgentTimelineItem
} from "../services/agents";

const EXAMPLE_TASKS = [
  "分析客户邮件并检索知识库后生成回复",
  "根据销售表格数据生成汇报 PPT",
  "查询制度文档并安排下周会议日程",
  "理解客户询价邮件诉求，检索产品报价与交付条款知识，再对照销售表格核对库存/区域业绩是否支持承诺，最后输出：可对外回复草稿 + 内部风险提示三条。"
];

function nowTime() {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

function initialLogs(): MultiAgentLogItem[] {
  return [
    {
      time: nowTime(),
      level: "info",
      message: "输入任务后点击「开始协同」。销售/表格任务可填 file_id 真实调用 Excel→PPT。"
    }
  ];
}

export type MultiAgentState = {
  task: string;
  fileId: string;
  emailId: string;
  loading: boolean;
  plan: string[];
  selectedAgents: MockAgentCard[];
  logs: MultiAgentLogItem[];
  summary: string;
  timeline: MultiAgentTimelineItem[];
  topology: CollaborationTopology | null;
  /** 流程图刷新键：拓扑变更或重置时递增，强制 ReactFlow 重挂载 */
  flowKey: number;
  expectedOutputs: ExpectedOutputItem[];
  submittedPrompt: string;
  taskId: string | null;
  status: string;
  setTask: (task: string) => void;
  setFileId: (fileId: string) => void;
  setEmailId: (emailId: string) => void;
  setLoading: (loading: boolean) => void;
  beginRun: (text: string) => void;
  applyRunResult: (payload: {
    taskId: string;
    status: string;
    plan: string[];
    selectedAgents: MockAgentCard[];
    summary: string;
    timeline: MultiAgentTimelineItem[];
    topology: CollaborationTopology | null;
    expectedOutputs: ExpectedOutputItem[];
    logs: MultiAgentLogItem[];
  }) => void;
  appendLogs: (items: MultiAgentLogItem[]) => void;
  markFailed: (message: string) => void;
  resetSession: () => void;
};

const initialState = {
  task: EXAMPLE_TASKS[0],
  fileId: "",
  emailId: "",
  loading: false,
  plan: [] as string[],
  selectedAgents: [] as MockAgentCard[],
  logs: initialLogs(),
  summary: "",
  timeline: [] as MultiAgentTimelineItem[],
  topology: null as CollaborationTopology | null,
  flowKey: 0,
  expectedOutputs: [] as ExpectedOutputItem[],
  submittedPrompt: "",
  taskId: null as string | null,
  status: "idle"
};

const LEGACY_STORAGE_KEY = "aioffice.multi_agent.last_run";

/** 点击「开始协同」后先展示总控节点，专业 Agent 随后逐个出现 */
export const ORCHESTRATOR_PLACEHOLDER_TOPOLOGY: CollaborationTopology = {
  nodes: [
    {
      id: "orchestrator",
      kind: "orchestrator",
      name: "总控 Agent",
      role: "任务分解、调度与结果整合",
      status: "running",
      duration: "",
      progress: "规划中…",
      output: null,
      layer: 0
    }
  ],
  edges: []
};

/** 清除旧版 localStorage 缓存，避免刷新后仍恢复流程图 */
if (typeof localStorage !== "undefined") {
  localStorage.removeItem(LEGACY_STORAGE_KEY);
}

export const useMultiAgentStore = create<MultiAgentState>((set) => ({
  ...initialState,

  setTask: (task) => set({ task }),
  setFileId: (fileId) => set({ fileId }),
  setEmailId: (emailId) => set({ emailId }),

  setLoading: (loading) => set({ loading }),

  beginRun: (text) =>
    set((state) => ({
      loading: true,
      status: "running",
      summary: "",
      plan: [],
      selectedAgents: [],
      timeline: [],
      topology: ORCHESTRATOR_PLACEHOLDER_TOPOLOGY,
      flowKey: state.flowKey + 1,
      expectedOutputs: [],
      submittedPrompt: text,
      logs: [
        ...state.logs,
        { time: nowTime(), level: "info", message: `提交任务：${text}` }
      ]
    })),

  applyRunResult: (payload) =>
    set((state) => ({
      loading: false,
      taskId: payload.taskId,
      status: payload.status,
      plan: payload.plan,
      selectedAgents: payload.selectedAgents,
      summary: payload.summary,
      timeline: payload.timeline,
      topology: payload.topology,
      flowKey: state.flowKey + 1,
      expectedOutputs: payload.expectedOutputs,
      logs: [...state.logs, ...payload.logs]
    })),

  appendLogs: (items) =>
    set((state) => ({
      logs: [...state.logs, ...items]
    })),

  markFailed: (message) =>
    set((state) => ({
      loading: false,
      status: "failed",
      logs: [
        ...state.logs,
        { time: nowTime(), level: "error", message }
      ]
    })),

  resetSession: () =>
    set({
      ...initialState,
      logs: initialLogs(),
      flowKey: 0
    })
}));

export { EXAMPLE_TASKS };
