import { Tour } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { getTutorialCompletion, getTutorialInstructions } from "../../pages/Tutorial";
import { useAuthStore } from "../../stores/auth";
import { getRoleTutorialSteps } from "./RoleOnboarding";

/** 页面内用 data-coach 标记；切换步骤时先发事件让页切到对应区域 */
export const FEATURE_COACH_EVENT = "aioffice-feature-coach";

export type FeatureCoachDetail = {
  path: string;
  step: number;
  view?: string;
};

type CoachTarget = {
  /** 发给页面对齐视图（切 Tab 等） */
  view?: string;
  /** data-coach 取值 */
  anchor: string;
  missing?: string;
};

/** 每一步只绑定明确的页面锚点，不按文案猜测目标。 */
const ANCHORED_COACH: Record<string, CoachTarget[]> = {
  "/workflow": [
    { view: "templates", anchor: "workflow-templates" },
    { view: "templates", anchor: "workflow-templates" },
    { view: "run", anchor: "workflow-run" },
    { view: "history", anchor: "workflow-history" },
    { view: "history", anchor: "workflow-history" }
  ],
  "/multi-agent": [
    { view: "task", anchor: "multi-task-input" },
    { view: "task", anchor: "multi-task-input" },
    { view: "run", anchor: "multi-run" },
    { view: "result", anchor: "multi-timeline" },
    { view: "result", anchor: "multi-output" }
  ],
  "/rag": [
    { anchor: "rag-page-title" },
    { anchor: "rag-create-kb" },
    { anchor: "rag-upload" },
    { anchor: "rag-documents" },
    { anchor: "rag-ask", view: "ask" },
    { anchor: "rag-results", view: "ask" }
  ],
  "/browser-agent": [
    { anchor: "browser-mode" },
    { anchor: "browser-query" },
    { anchor: "browser-results", missing: "请先输入关键词并点击「搜索」，等待搜索结果出现。" },
    { anchor: "browser-results", missing: "请先完成一次「搜索」，并打开可信来源。" },
    { anchor: "browser-preview", missing: "请先对一条搜索结果点击「抓取」。" },
    { anchor: "browser-mode" }
  ]
};

const target = (anchor: string, view?: string, missing?: string): CoachTarget => ({ anchor, view, missing });
const LESSON_COACH: Record<string, CoachTarget[]> = {
  "从工作台开始": [
    target("home-pending"),
    target("home-pending"),
    target("home-activity"),
    target("home-activity"),
    target("home-activity")
  ],
  "让 AI 办公助手帮你起草": [
    target("assistant-history"),
    target("assistant-history"),
    target("assistant-input"),
    target("assistant-results"),
    target("assistant-results")
  ],
  "安排日程与会议": [
    target("calendar-create"),
    target("calendar-create"),
    target("calendar-form", undefined, "请先点击「新建日程」打开填写窗口。"),
    target("calendar-board"),
    target("calendar-board")
  ],
  "处理邮件与审批": [
    target("email-list"),
    target("email-list", undefined, "请先选择一封邮件；空箱时先上传 .eml。"),
    target("email-summary", undefined, "请先选择邮件并「展开 AI」。"),
    target("email-result", undefined, "请先完成「一键总结」或「提取」。"),
    target("email-result")
  ],
  "发起与跟进 OA 审批": [
    target("oa-mine", "mine"),
    target("oa-create", "mine", "当前角色需要具备发起审批权限。"),
    target("oa-create", "mine"),
    target("oa-list", "mine"),
    target("oa-list", "mine")
  ],
  "处理审批待办": [
    target("oa-todo", "todo"),
    target("oa-list", "todo"),
    target("oa-actions", "todo", "请先选择待办并展开审批操作区。"),
    target("oa-list", "todo"),
    target("oa-list", "todo")
  ],
  "管理个人考勤": [
    target("attendance-summary", "today"),
    target("attendance-summary", "today"),
    target("attendance-records", "today"),
    target("attendance-review", "makeup", "缺卡时请切换到「补卡申请」。"),
    target("attendance-appeal", "appeal", "申诉时请切换到「异常申诉」。")
  ],
  "查看团队考勤": [
    target("attendance-team", "team-today"),
    target("attendance-team", "team-today"),
    target("attendance-day", "team-today"),
    target("attendance-team", "team-today"),
    target("attendance-team", "team-today")
  ],
  "审核考勤异常": [
    target("attendance-review", "makeup"),
    target("attendance-review", "makeup"),
    target("attendance-review", "makeup"),
    target("attendance-appeal", "appeal"),
    target("attendance-appeal", "appeal")
  ],
  "交办与跟进团队任务": [
    target("dispatch-person"),
    target("dispatch-person"),
    target("dispatch-input"),
    target("dispatch-list"),
    target("dispatch-list")
  ],
  "配置和审核自动化流程": [
    target("workflow-templates", "templates"),
    target("workflow-templates", "templates"),
    target("workflow-run", "run"),
    target("workflow-history", "history"),
    target("workflow-history", "history")
  ],
  "让多 Agent 协同处理复杂任务": [
    target("multi-task-input", "task"),
    target("multi-task-input", "task"),
    target("multi-run", "run"),
    target("multi-timeline", "result"),
    target("multi-output", "result")
  ],
  "建立企业知识库": [
    target("rag-page-title"),
    target("rag-create-kb"),
    target("rag-upload"),
    target("rag-documents"),
    target("rag-ask", "ask"),
    target("rag-results", "ask")
  ],
  "用 Excel Agent 处理表格": [
    target("excel-upload"),
    target("excel-upload"),
    target("excel-preview", undefined, "请先上传测试表格，解析成功后会出现数据预览。"),
    target("excel-stats", undefined, "请先上传并解析测试表格，再查看 Sheet 与基础统计。"),
    target("excel-preview")
  ],
  "分析业务数据": [
    target("data-upload"),
    target("data-question", undefined, "请先上传测试表格，分析设置中才会出现提问框。"),
    target("data-results", undefined, "请先输入问题并点击「提问」，等待分析结果生成。"),
    target("data-results"),
    target("data-results")
  ],
  "生成汇报 PPT": [
    target("ppt-topic"),
    target("ppt-topic"),
    target("ppt-outline"),
    target("ppt-outline"),
    target("ppt-export")
  ],
  "使用浏览器调研 Agent": [
    target("browser-mode"),
    target("browser-query"),
    target("browser-results", undefined, "请先输入关键词并点击「搜索」，等待搜索结果出现。"),
    target("browser-results", undefined, "请先完成一次「搜索」，并打开可信来源。"),
    target("browser-preview", undefined, "请先对一条搜索结果点击「抓取」。"),
    target("browser-mode")
  ],
  "查看运营数据看板": [
    target("viz-controls"),
    target("viz-controls"),
    target("viz-save"),
    target("viz-dashboards")
  ],
  "检查系统集成": [
    target("integration-list"),
    target("integration-test", undefined, "连接器列表加载后，每条连接器右侧会出现「检测」按钮。"),
    target("integration-logs"),
    target("integration-logs")
  ],
  "管理系统与权限": [
    target("settings-users", "roles", "需要角色管理权限才能查看用户角色列表。"),
    target("settings-users", "roles"),
    target("settings-assign", "roles"),
    target("settings-assign", "roles"),
    target("settings-users", "roles")
  ],
};

function queryCoachAnchor(anchor: string) {
  return Array.from(document.querySelectorAll<HTMLElement>(`[data-coach="${anchor}"]`)).find(
    (element) => element.getClientRects().length > 0 && getComputedStyle(element).visibility !== "hidden"
  ) || null;
}

function dispatchCoachPrepare(path: string, step: number, view?: string) {
  window.dispatchEvent(
    new CustomEvent<FeatureCoachDetail>(FEATURE_COACH_EVENT, {
      detail: { path, step, view }
    })
  );
}

export default function FeatureCoach() {
  const location = useLocation();
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const title = new URLSearchParams(location.search).get("tutorial");
  const feature = useMemo(
    () => getRoleTutorialSteps(user?.permissions).find((item) => item.title === title),
    [title, user?.permissions]
  );
  const [current, setCurrent] = useState(0);
  const [readyKey, setReadyKey] = useState("");
  const [activeTarget, setActiveTarget] = useState<HTMLElement | null>(null);
  const hints = useMemo(
    () =>
      feature
        ? [
            ...getTutorialInstructions(feature),
            `做完后请这样确认：${getTutorialCompletion(feature.title)}`,
            "引导完成后，你可以继续自行操作；之后需要帮助时，从左侧“新手教程”重新开启即可。"
          ]
        : [],
    [feature]
  );

  const anchored = feature ? LESSON_COACH[feature.title] || ANCHORED_COACH[feature.path] : undefined;
  const targetMeta = anchored?.[Math.min(current, anchored.length - 1)];
  const stepKey = `${location.pathname}:${title}:${current}`;

  useEffect(() => setCurrent(0), [title, location.pathname]);

  useEffect(() => {
    if (!feature || !title || location.pathname !== feature.path) {
      setReadyKey("");
      return;
    }
    setReadyKey("");
    setActiveTarget(null);
    const refresh = () => {
      const element = targetMeta ? queryCoachAnchor(targetMeta.anchor) : null;
      setActiveTarget((previous) => previous === element ? previous : element);
      if (element) setReadyKey(stepKey);
    };
    dispatchCoachPrepare(feature.path, current, targetMeta?.view);
    const retry = window.setTimeout(() => dispatchCoachPrepare(feature.path, current, targetMeta?.view), 120);
    // Watch lazy tabs, uploads and conditional results, including disappearance of a target.
    const observer = new MutationObserver(refresh);
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "hidden"] });
    const frame = window.requestAnimationFrame(refresh);
    const timeout = window.setTimeout(() => { refresh(); setReadyKey(stepKey); }, 1200);
    return () => {
      observer.disconnect();
      window.clearTimeout(retry);
      window.clearTimeout(timeout);
      window.cancelAnimationFrame(frame);
    };
  }, [current, feature, title, location.pathname, stepKey, targetMeta]);

  if (!title || !feature || location.pathname !== feature.path) return null;

  const closeGuide = () => navigate(location.pathname, { replace: true });
  const lastIndex = hints.length - 1;

  return (
    <Tour
      key={stepKey}
      open={readyKey === stepKey}
      current={current}
      onChange={(next) => setCurrent(next)}
      onClose={closeGuide}
      type="primary"
      scrollIntoViewOptions={{ block: "center", behavior: "instant" }}
      steps={hints.map((hint, index) => ({
          title:
            index === 0
              ? `开始使用：${feature.title}`
              : index === lastIndex
                ? "引导完成"
                : `步骤 ${index + 1}`,
          description: index === current && !activeTarget
            ? `${hint}\n\n${targetMeta?.missing || "当前目标尚未显示，请先完成前面的操作或等待页面加载。可关闭引导进行操作，再从教程重新进入。"}`
            : hint,
          target: index === current ? activeTarget : null,
          nextButtonProps: {
            children: index === lastIndex ? "完成引导" : "下一条"
          },
          prevButtonProps: {
            children: "上一条",
            style: index === 0 ? { display: "none" } : undefined
          }
        }))}
    />
  );
}
