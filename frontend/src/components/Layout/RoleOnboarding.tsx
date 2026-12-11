import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  CalendarOutlined,
  CheckCircleFilled,
  DatabaseOutlined,
  FileExcelOutlined,
  FilePptOutlined,
  GlobalOutlined,
  LeftOutlined,
  MailOutlined,
  RightOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  SettingOutlined,
  TeamOutlined,
  UserOutlined,
} from "@ant-design/icons";
import { Button, Modal, Progress, Tag } from "antd";
import { useNavigate } from "react-router-dom";
import { hasPermission } from "../../constants/roles";
import { useAuthStore } from "../../stores/auth";

export type TutorialStep = {
  title: string;
  description: string;
  firstAction: string;
  action: string;
  path: string;
  permission?: string;
  icon: ReactNode;
};

const STEPS: TutorialStep[] = [
  {
    title: "从工作台开始",
    description: "「智能办公工作台」汇总待处理任务数量与最近活动，是每天开工最稳妥的入口。",
    firstAction: "先看顶部「待处理任务」数字，再在「最近活动」点一条记录跟进；空列表时不必造假数据。",
    action: "打开工作台",
    path: "/home",
    icon: <RobotOutlined />,
  },
  {
    title: "让 AI 办公助手帮你起草",
    description: "用自然语言生成周报、纪要、翻译或任务草稿；结果必须人工核对后再采用。",
    firstAction: "在右侧「历史对话」点「查看全部 >」→「新建对话」，输入“把今天的待办整理成三条”后点「发送」。",
    action: "打开办公助手",
    path: "/assistant",
    permission: "agent:assistant",
    icon: <RobotOutlined />,
  },
  {
    title: "安排日程与会议",
    description: "在统一日历里创建会议与个人安排；冲突时段会提示，避免硬性覆盖。",
    firstAction: "点「新建日程」，填写「会议标题（必填）」与约 15 分钟时段，再「创建并发送」或「保存草稿」。",
    action: "查看日程",
    path: "/calendar",
    permission: "calendar:write",
    icon: <CalendarOutlined />,
  },
  {
    title: "处理邮件与审批",
    description: "邮件 Agent 可对正文做「一键总结」「提取」并起草回复；空箱需先上传 .eml。",
    firstAction: "打开一封邮件并「展开 AI」，在「AI 摘要」点「一键总结」，用原文核对后再考虑回复草稿。",
    action: "打开邮件",
    path: "/email",
    permission: "email:use",
    icon: <MailOutlined />,
  },
  {
    title: "发起与跟进 OA 审批",
    description: "提交请假、报销、出差等申请，并在「我发起的」追踪当前审批节点。",
    firstAction: "切到「我发起的」，点「请假申请」等类型填最少字段后「提交申请」，再看流程节点。",
    action: "打开 OA 审批",
    path: "/oa",
    permission: "oa:view",
    icon: <SafetyCertificateOutlined />,
  },
  {
    title: "管理个人考勤",
    description: "PC「考勤中心」核对今日汇总与打卡流水；实际上班打卡在小程序，漏打卡可在此补卡/申诉。",
    firstAction: "在「今日考勤」查看「今日汇总」与「今日打卡流水」；打卡请用移动端，缺卡再走「补卡申请」。",
    action: "前往考勤",
    path: "/attendance",
    permission: "attendance:self",
    icon: <UserOutlined />,
  },
  {
    title: "查看团队考勤",
    description: "在「团队今日 / 团队统计」查看本部门出勤与异常，不能代替成员提交补卡。",
    firstAction: "切换到「团队今日」，选日期查看本部门出勤，只跟进异常项。",
    action: "打开考勤中心",
    path: "/attendance",
    permission: "attendance:team",
    icon: <TeamOutlined />,
  },
  {
    title: "审核考勤异常",
    description: "在「待审补卡（HR/管理员）」与「待审申诉」中按记录与说明决定通过或驳回。",
    firstAction: "打开「补卡申请」中的「待审补卡（HR/管理员）」，核对后再通过/驳回；再处理「异常申诉」。",
    action: "处理考勤审核",
    path: "/attendance",
    permission: "attendance:review",
    icon: <SafetyCertificateOutlined />,
  },
  {
    title: "处理审批待办",
    description: "「待我审批」只显示轮到你的节点；同意/驳回后可在「已处理」回溯意见。",
    firstAction: "切到「待我审批」，打开单据阅读内容与节点后，点「同意」或「驳回」并「提交审批」。",
    action: "查看审批待办",
    path: "/oa",
    permission: "oa:approve",
    icon: <SafetyCertificateOutlined />,
  },
  {
    title: "配置和审核自动化流程",
    description: "在「流程配置」用模板跑通自动化，并在「执行历史」核对输入、输出与人工审核点。",
    firstAction: "顶栏切「流程配置」→「模板中心」载入模板，点「运行」后到「执行历史」核对结果。",
    action: "进入待审中心",
    path: "/workflow",
    permission: "agent:workflow",
    icon: <TeamOutlined />,
  },
  {
    title: "交办与跟进团队任务",
    description: "在「派发台」指定经办人并发出任务，经办理与验收闭环跟进进度。",
    firstAction: "在「发给谁」选经办人，输入测试任务后点「发出」；办结路径为「开始办理」→「提交验收」→「验收通过」。",
    action: "打开任务交办",
    path: "/dispatch",
    permission: "agent:workflow",
    icon: <TeamOutlined />,
  },
  {
    title: "让多 Agent 协同处理复杂任务",
    description: "「复杂任务 · 协同」会拆分跨模块事项，并在时间线保留每步结果供你核对。",
    firstAction: "在顶部输入短问题或点示例芯片，点「开始协同」，再核对「协同时间线」与「最终输出」（可点「去查看」跳转）。",
    action: "进入协同中心",
    path: "/multi-agent",
    permission: "agent:multi",
    icon: <TeamOutlined />,
  },
  {
    title: "建立企业知识库",
    description: "上传制度或项目资料后，基于「解析完成」的文档做带引用的问答，而不是凭空编写。",
    firstAction: "在「知识库目录」点「新建」创建“新手练习库”，上传脱敏文档，等状态变为「解析完成」再在「智能问答」提问。",
    action: "打开知识库",
    path: "/rag",
    permission: "agent:rag",
    icon: <DatabaseOutlined />,
  },
  {
    title: "用 Excel Agent 处理表格",
    description: "上传表格后核对「数据预览」与「Sheet 与基础统计」；清洗请到数据分析页。",
    firstAction: "切到「上传文件」，上传公开测试表，先确认预览列名与统计无误。",
    action: "打开 Excel Agent",
    path: "/excel",
    permission: "agent:excel",
    icon: <FileExcelOutlined />,
  },
  {
    title: "分析业务数据",
    description: "对已上传表格做自然语言提问、清洗与趋势分析；结论必须能用原表复核。",
    firstAction: "在「上传 Excel 文件」上传测试表，于「智能问答」输入可验证问题后点「提问」，并用原表核对。",
    action: "打开数据分析",
    path: "/data",
    permission: "agent:data",
    icon: <FileExcelOutlined />,
  },
  {
    title: "生成汇报 PPT",
    description: "按主题生成大纲或详细文稿并导出；框架由 AI 搭，事实与数字由你确认。",
    firstAction: "填写「PPT 主题」并选 3 页，点「生成大纲」（或开「详细长文」后生成详细文稿），核对后再「导出 PPT」。",
    action: "打开 PPT Agent",
    path: "/ppt",
    permission: "agent:ppt",
    icon: <FilePptOutlined />,
  },
  {
    title: "使用浏览器调研 Agent",
    description: "任务模式为「研究 / 搜索 / 抓取」，只适合公开网页；结论需回到来源链接验证。",
    firstAction: "模式选「搜索」，输入公开关键词后点「搜索」；核对来源后再「抓取」，完整调研再切「研究」。",
    action: "打开浏览器 Agent",
    path: "/browser-agent",
    permission: "agent:browser",
    icon: <GlobalOutlined />,
  },
  {
    title: "查看运营数据看板",
    description: "按「近 7/14/30 天」查看平台指标，并可「保存看板」；演示数字不作经营结论。",
    firstAction: "先切换右上角时间范围观察图表变化，确认口径后再点「保存看板」。",
    action: "打开数据看板",
    path: "/viz",
    permission: "system:viz",
    icon: <DatabaseOutlined />,
  },
  {
    title: "检查系统集成",
    description: "查看连接器状态与「最近检测日志」；只对已授权连接执行「检测」。",
    firstAction: "先看连接状态与日志，再仅对已授权连接点行内「检测」，确认无异常后再继续。",
    action: "打开系统集成",
    path: "/integration",
    permission: "agent:integration",
    icon: <SettingOutlined />,
  },
  {
    title: "管理系统与权限",
    description: "在「角色管理」分配并锁定用户角色；坚持最小权限，改权后需对方重新登录验证。",
    firstAction: "打开「角色管理」先只读列表；确需授权时填手机号选角色点「分配并锁定」，并安排重新登录验证。",
    action: "打开系统设置",
    path: "/settings",
    permission: "system:settings",
    icon: <SafetyCertificateOutlined />,
  },
];

export function getRoleTutorialSteps(permissions: string[] | undefined): TutorialStep[] {
  return STEPS.filter((step) => !step.permission || hasPermission(permissions, step.permission));
}

export function getFirstDayPlan(role?: string) {
  if (role === "admin") return ["确认你的角色和系统设置", "查看工作台与待处理事项", "先用测试资料体验一个 Agent 模块"];
  if (role === "dept_manager") return ["查看待我审批和团队考勤", "创建一条测试任务", "运行一个已有自动化流程"];
  if (role === "hr") return ["查看待我审批的申请", "检查考勤异常审核", "用知识库查询一条制度"];
  if (role === "finance") return ["查看待我审批的单据", "上传一份测试表格", "用数据分析核对一个指标"];
  return ["查看今天的待办", "安排一条日程或处理一封邮件", "需要时发起一条 OA 申请"];
}

export default function RoleOnboarding({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const [index, setIndex] = useState(0);
  const steps = useMemo(() => getRoleTutorialSteps(user?.permissions), [user?.permissions]);
  const storageKey = `aioffice-onboarding-v3:${user?.phone || "anonymous"}:${user?.role || "employee"}`;
  const lastStep = Math.max(steps.length - 1, 0);

  useEffect(() => {
    if (open) setIndex(0);
  }, [open, user?.role]);

  const finish = () => {
    localStorage.setItem(storageKey, "done");
    onClose();
  };

  const current = steps[index];
  const plan = getFirstDayPlan(user?.role);
  if (!current) return null;

  return (
    <Modal
      open={open}
      onCancel={onClose}
      width={620}
      destroyOnHidden
      footer={
        <div className="flex items-center justify-between gap-3">
          <Button type="text" onClick={onClose}>稍后再看</Button>
          <div className="flex gap-2">
            {index > 0 && <Button icon={<LeftOutlined />} onClick={() => setIndex((value) => value - 1)}>上一步</Button>}
            {index < lastStep ? (
              <Button type="primary" onClick={() => setIndex((value) => value + 1)}>下一步 <RightOutlined /></Button>
            ) : (
              <Button type="primary" icon={<CheckCircleFilled />} onClick={finish}>完成教程</Button>
            )}
          </div>
        </div>
      }
      title={null}
    >
      <div className="pt-3">
        <div className="flex items-start gap-4">
          <div className="w-12 h-12 shrink-0 rounded-2xl bg-[#eaf1ff] text-[#2457e6] text-xl flex items-center justify-center">
            {current.icon}
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-xs font-semibold tracking-[0.14em] text-[#246bfe] uppercase">你的 {user?.roleLabel || "员工"} 第一天上手路线</div>
            <h2 className="mt-1 mb-2 text-[22px] leading-tight text-slate-900">{current.title}</h2>
            <div className="text-xs font-semibold text-slate-500 mt-3 mb-1">这个功能能帮你做什么</div>
            <p className="m-0 text-sm leading-6 text-slate-600">{current.description}</p>
          </div>
        </div>
        <div className="mt-7 rounded-2xl border border-[#e4e9f2] bg-[#f8faff] p-4">
          <div className="flex items-center justify-between gap-4 mb-3">
            <span className="text-xs text-slate-500">第 {index + 1} / {steps.length} 步</span>
            <Tag color="blue" className="!m-0">按当前权限生成</Tag>
          </div>
          <Progress percent={Math.round(((index + 1) / steps.length) * 100)} showInfo={false} strokeColor="#2457e6" trailColor="#dfe8fb" />
          <div className="mt-4 rounded-xl bg-white border border-[#e4e9f2] px-3 py-2.5">
            <div className="text-xs font-semibold text-slate-700 mb-1">第一次这样做</div>
            <div className="text-xs leading-5 text-slate-600">{current.firstAction}</div>
          </div>
          {index === 0 && (
            <div className="mt-3 rounded-xl border border-[#dbe8ff] bg-[#eff5ff] px-3 py-2.5">
              <div className="text-xs font-semibold text-[#2457e6] mb-1.5">你第一天只要完成这 3 件事</div>
              <ol className="m-0 pl-4 text-xs leading-5 text-slate-700">
                {plan.map((item) => <li key={item}>{item}</li>)}
              </ol>
            </div>
          )}
          <Button className="mt-4" type="primary" onClick={() => { navigate(current.path); onClose(); }}>
            {current.action}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

export function useShouldShowOnboarding() {
  const user = useAuthStore((state) => state.user);
  const key = `aioffice-onboarding-v3:${user?.phone || "anonymous"}:${user?.role || "employee"}`;
  return Boolean(user && localStorage.getItem(key) !== "done");
}
