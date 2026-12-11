import { CheckCircleFilled, CompassOutlined, PlayCircleOutlined } from "@ant-design/icons";
import { Button, Card, Empty, Modal, Progress, Tag } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getRoleTutorialSteps, type TutorialStep } from "../../components/Layout/RoleOnboarding";
import { useAuthStore } from "../../stores/auth";

const SIMPLE_LESSONS: Record<string, string[]> = {
  "从工作台开始": [
    "打开左侧「工作台」，确认页面标题为「智能办公工作台」。第一次练习只观察已有数据，不要为练手伪造业务任务。",
    "查看顶部 KPI 卡片中的「待处理任务」数字（琥珀色卡片；蓝色的是「已完成任务」）。这里只展示数量，卡片本身不可点击进入详情。",
    "向下找到「最近活动」卡片。有记录时查看标题与状态 Tag（成功 / 运行中 / 等待审核 / 等待中 / 失败），点击一条可跳到对应功能页跟进。",
    "若「最近活动」为空，会出现“运行 Agent 后，活动会集中显示在这里”——此时无需创建测试数据，直接学下一课即可。",
    "可用顶部快捷操作（如「待审中心」「处理邮件」）验证跳转是否正常，确认后返回工作台。"
  ],
  "让 AI 办公助手帮你起草": [
    "打开左侧「AI 办公助手」。第一次练习只用测试话术，不要粘贴真实客户合同、身份证号或未脱敏名单。",
    "在右侧「历史对话」点击「查看全部 >」，在弹出窗口点击「新建对话」，确保从空白会话开始。",
    "在底部输入框输入「把今天的待办整理成三条」，然后点击「发送」（也可先点上方芯片「写周报」再改写内容）。",
    "在对话结果区阅读生成内容，核对是否符合你的意图；确认无误后再复制或采用。",
    "需要附件时，可点「上传文件」或 Ctrl+V 粘贴图片；发送后右侧历史应出现本轮对话。若结果不可用，重新表述需求再试，不要把未核对草稿直接外发。"
  ],
  "安排日程与会议": [
    "打开左侧「日程管理」。第一次练习只创建测试日程，避免占用真实会议室或通知真实参会人。",
    "点击顶部「新建日程」，打开填写窗口。在「会议标题（必填）」填写例如“新手练习-15分钟测试”，再确认开始时间与结束时间（建议约 15 分钟）。",
    "其余字段可保持默认。若出现冲突提示「该时段已有日程」，请改时间后再保存，不要强行覆盖。",
    "点击「创建并发送」或「保存草稿」。成功后关闭窗口，在日历看板（月视图/周视图）确认该日程出现在正确日期与时间。",
    "练习结束后，点开该日程进入「编辑日程」并删除，避免测试提醒干扰真实安排。"
  ],
  "处理邮件与审批": [
    "打开左侧「邮件 Agent」。若列表提示「真实邮件箱为空」，先点「上传 .eml」导入一封可公开的测试邮件；不要上传含真实隐私的邮箱导出。",
    "在左侧邮件列表点开一封邮件，右侧详情应显示正文。若 AI 面板收起，点击「展开 AI」。",
    "在「AI 摘要」卡片点击「一键总结」，等待提示摘要已生成；再用原文逐句核对，确认没有编造关键事实。",
    "可选：在「关键信息提取」点「提取」，需要排期时再点「转为任务」（无明确日期时会默认明天）——创建前请确认标题与时间。",
    "「智能回复建议」可点「生成回复」练习，但不要把未人工审核的草稿直接点「回复」外发。"
  ],
  "发起与跟进 OA 审批": [
    "打开左侧「OA 审批」，先切换到页签「我发起的」（不是「我的申请」）。第一次请用测试事由，不要提交真实合同或未脱敏报销单。",
    "在列表上方的申请类型条中，点击「请假申请」（也可选报销/出差等）。打开表单后只填最少必要字段，例如类型、日期区间与事由。",
    "确认无误后点击「提交申请」（也可先「保存草稿」）。若提示当前身份无权发起，说明角色仅有审批权，请改学「处理审批待办」。",
    "提交后仍停留在「我发起的」，在「审批列表」找到新单据，打开详情查看流程号、状态（待审批等）与当前节点。",
    "你应能说清“卡在哪一节点、下一步谁处理”；练习单据若可撤回/作废，按制度处理，避免堆积测试单。"
  ],
  "管理个人考勤": [
    "打开左侧「考勤中心」，默认进入「今日考勤」。本页用于核对记录与提交补卡/申诉；PC 端没有上班打卡按钮，实际上班打卡请用移动端小程序考勤（人脸/定位）。",
    "先查看「今日汇总」卡片中的出勤概况，再核对「生效班次」说明，确认班次规则与你理解一致。",
    "向下查看「今日打卡流水」。有记录时核对时间与结果；若为空，先完成小程序打卡，再回到本页点击刷新相关区域查看是否写入。",
    "若漏打卡：切换到「补卡申请」，在「提交补卡」填写日期、类型（上班/下班）与理由后提交；提交后在「我的补卡记录」确认状态。",
    "若对判定有异议：切换到「异常申诉」，在「提交申诉」填写日期与说明；不要代替他人提交补卡或申诉。"
  ],
  "查看团队考勤": [
    "打开「考勤中心」。需具备团队查看权限；若看不到团队页签，说明当前角色无此权限，请改学个人考勤或联系管理员。",
    "切换到「团队今日」（不是笼统的「团队」）。用日期选择器选一天，查看「本部门今日打卡」或团队出勤概况。",
    "重点关注迟到、早退、缺勤等异常项；只查看自己权限范围内的部门成员数据。",
    "需要更长周期时，可再切「团队统计」看汇总；不要代替成员在「补卡申请」里替人提交。",
    "核对完成后，你应能指出至少一名异常成员及其异常类型（若当日无人异常，能说明“当日无异常”即可）。"
  ],
  "审核考勤异常": [
    "打开「考勤中心」。本课需要 HR/管理员审核权限；若看不到待审区域，请确认角色后改学其他课。",
    "切换到「补卡申请」页签，找到卡片「待审补卡（HR/管理员）」。逐条查看日期、类型、理由与关联打卡记录。",
    "确认事实后再点「通过」或「驳回」；驳回时填写清楚意见。操作后在列表中应能再次看到处理结果。",
    "再切换到「异常申诉」页签，在「待审申诉」中阅读说明与相关记录，同样按制度「通过」或「驳回」。",
    "不要批量盲目通过；每条审核都应能在列表中回溯到处理意见。"
  ],
  "处理审批待办": [
    "打开「OA 审批」，切换到页签「待我审批」。这里只会出现轮到你处理的节点；部门/HR/财务各自只能处理对应单据。",
    "在「审批列表」打开一条待办，阅读申请内容、附件与当前流程节点；必要时点「展开 AI」查看「生成 AI 审批建议」，但最终决定以制度为准。",
    "在审批操作区选择「同意」或「驳回」（需要时可用「转交」）。填写处理意见后点击「提交审批」。",
    "提交后该单应从「待我审批」减少或消失；可到「已处理」核对处理意见与决定是否一致。",
    "不要在未读完申请内容前点同意；也不要用无权限身份强行操作（系统会拦截）。"
  ],
  "配置和审核自动化流程": [
    "打开「智能处理 / 待审」对应的工作流页。顶部先切换到「流程配置」（不要停在「待审工作台」）。第一次请用现成模板与测试数据，不要对生产关键流程连续狂点运行。",
    "在子页签打开「模板中心」，选择一个已有模板并确认「载入模板」，使画布出现节点。",
    "回到画布工具栏，可勾选「快速演示」后点击「运行」。等待运行状态结束；若弹出「工作流待人工审核」，按提示在弹窗中处理。",
    "打开子页签「执行历史」，逐条查看输入、输出、最终状态，以及是否存在人工审核节点。",
    "你应能说清“这次跑了哪些步骤、卡在哪、最终成功还是失败”；不要把未看历史的一次点击当成验收通过。"
  ],
  "交办与跟进团队任务": [
    "打开「任务交办」。中间为「派发台」。第一次请交办测试任务给自己或已授权同事，不要向无关手机号派发真实业务。",
    "在「发给谁」区域选择经办人（模式「单独」）。确认选中对象正确后再写内容。",
    "在交办输入框填写一句可验证的测试任务，例如“请在今天内确认新手教程交办通路”。需要时可点「更多选项」补充标题与期限；类型可保持「交办」。",
    "确认经办人后点击「发出」。左侧列表（可筛「我交办的 / 办理中 / 全部」）应出现新任务，状态多为「待接收」等。",
    "跟进时在列表点开事单查看会话；办结路径一般为经办人点「开始办理」→「提交验收」→ 派发人点「验收通过」。练习结束后请验收关闭或取消测试任务，避免堆积。"
  ],
  "让多 Agent 协同处理复杂任务": [
    "打开「复杂任务 · 协同」。第一次用短、可验证的问题试跑；不要输入未公开客户资料或要求访问内网系统。",
    "在顶部任务输入框填写问题，或点击下方示例芯片（例如分析邮件并检索知识库后生成回复一类示例）。",
    "点击「开始协同」，等待系统拆分并调度子任务。可在「执行历史」或当前运行视图观察进度。",
    "查看「协同时间线」中各 Agent 步骤是否完成，再阅读「最终输出」。产物条目上可点「去查看」或「去邮件 Agent」等跳转按钮核对中间产物。",
    "只有当你能把结论追溯到时间线中的子任务或资料来源时，才可采用结果；不要把未验证汇总直接当对外正式回复。"
  ],
  "建立企业知识库": [
    "先确认你在左侧选中的是「AI 知识库 (RAG)」。第一次练习请只使用公开或脱敏文件，不要上传身份证、合同原件、客户名单等真实敏感资料。",
    "在「知识库目录」右上角点击「新建」，弹出「新建知识库」。名称填写“新手练习库”，描述可填“用于验证检索引用”；分类可保持默认「公司制度」或按需调整，然后点击「创建」。成功后左侧目录会出现并自动选中该知识库。",
    "在右侧「文档管理」区域点击「上传」或把文件拖入上传框。选择一份 PDF、DOCX、XLSX、TXT、MD 或 CSV 测试文件，单个文件不要超过 30MB；上传后不要立刻提问。",
    "观察该文件的处理状态：先是「等待入库」或「解析中」，变为「解析完成」才表示解析、分块和索引都完成。若显示「失败」，点击错误提示，先检查文件格式、大小和内容是否可读取。",
    "切到「智能问答」页签，在输入框提一个答案明确写在文档里的问题，例如文档有“报销上限为 500 元”，就问“这份资料规定的报销上限是多少？”。点击「发送」，等待回答完成。",
    "检查回答下方的引用：应能看到刚上传的文件名、片段或页码。点击引用核对原文；如果没有引用、答案与原文不符，不要采用该结论，应调整问题或确认文档状态已是「解析完成」。"
  ],
  "用 Excel Agent 处理表格": [
    "打开「Excel Agent」。第一次请上传可公开的测试表（.xlsx / .xlsm / .csv，建议 ≤50MB），不要用含薪酬、身份证的真实表。",
    "顶部切换到「上传文件」（不要先走「AI 生成表格」除非你要练生成）。在「上传 Excel 文件」区域点击或拖拽上传。",
    "上传成功后查看「数据预览」：确认工作表、列名与前几行数据正确，没有串列或乱码。",
    "再打开「Sheet 与基础统计」，核对行数、列数等是否与原文件一致；需要时再看「图表分析」。",
    "本页不做「数据清洗」（清洗在「数据分析」）。确认预览无误即可；原始上传文件不应被本页改写覆盖。"
  ],
  "分析业务数据": [
    "打开「数据分析」。若提示请先上传，在「上传 Excel 文件」区域上传可公开测试表，等待解析完成。需要先造表示例表时，可点提示中的「去 AI 生成表格」跳到 Excel Agent。",
    "解析完成后，在「智能问答（自然语言查询）」输入一个能从表中直接验证的问题，例如“销售额的最大值”或“本月总销售额是多少”，点击「提问」。",
    "在结果区阅读答案，并用原表相同筛选/汇总条件手工复核；不一致时先检查日期列、筛选条件与所选工作表。",
    "可选：在「数据清洗」点「执行清洗」，或在「趋势分析」点「生成趋势」、在「AI 洞察报告」点「生成洞察报告」——每步都要以原表可复核为准。",
    "不要把演示结论直接当作正式经营决策；原始文件应保持可回溯。"
  ],
  "生成汇报 PPT": [
    "打开「PPT Agent」。第一次用短主题试跑，例如“新手教程演示（测试）”，页数先选 3；不要填入未核实的经营数据当正式汇报。",
    "在「PPT 主题」填写主题，确认「页数」与「演示风格」（如科技蓝）。需要长文时可打开「详细长文」；「自动配图」按需勾选。",
    "点击顶部「生成大纲」；若开启了详细长文，按钮会变为「生成详细文稿」。等待预览区出现标题与要点。",
    "逐页检查标题、数字、措辞与配图是否准确；有问题先改主题/页数重新生成，不要直接导出错误稿。",
    "确认后点击顶部「导出 PPT」下载。导出前你应已人工检查每一页关键表述。"
  ],
  "使用浏览器调研 Agent": [
    "打开「浏览器 Agent」。顶部任务模式 Segmented 可选「研究 / 搜索 / 抓取」。第一次请选「搜索」练习公开网页检索；不要输入公司内网地址、需登录站点、账号密码或未公开业务数据。",
    "在问题框输入可公开验证的关键词，例如“中华人民共和国法定节假日 2026”。确认模式旁提示为「快速搜索」后，点击右侧「搜索」。先不要一上来选「研究」。",
    "等待「执行步骤」完成，再查看「搜索结果」。每条应含标题、域名、摘要和「抓取」按钮；优先选政府、学校、正式机构或原始发布方。",
    "先点击结果标题在新标签打开原网页，确认可访问且内容与摘要一致。回到系统后，对该条点击「抓取」。",
    "抓取成功后，在「页面预览」阅读网址与正文，不要只看摘要。若内容无关、来源不可靠或含敏感信息，不要引用。",
    "需要完整调研时，再把模式切到「研究」（提示为「深度研究（搜索+抓取+摘要）」），输入同样清晰的问题并点「开始研究」。导出或采用结论前，逐条打开关键来源核对。"
  ],
  "查看运营数据看板": [
    "打开「数据可视化」。页面没有名为「概览」的页签；请直接看右上角时间范围「近 7 天 / 近 14 天 / 近 30 天」。",
    "切换不同时间范围，观察下方图表与指标（如活跃趋势、模块使用分布等）是否随之变化，并记下当前统计口径。",
    "确认口径后，点击右上角「保存看板」，填写名称保存；随后在下方「我的看板」卡片中应能看到该条目（空列表时会提示暂无保存的看板）。",
    "不要把演示环境指标当作正式经营结论；需要刷新时点「刷新」。"
  ],
  "检查系统集成": [
    "打开「系统集成」。先查看「连接器列表」中各连接状态（已连接 / 未配置 / 异常），再看「最近检测日志」。",
    "仅对已授权且你理解用途的连接器，点击该行右侧「检测」（也可谨慎使用「全部检测」）。不要对不熟悉的生产连接做探测。",
    "检测后在「最近检测日志」确认没有失败或异常调用；可打开「详情」核对环境摘要（脱敏）是否符合预期。",
    "日志异常时先停止继续测试，查明目标系统是否允许本次调用后再试。"
  ],
  "管理系统与权限": [
    "打开「系统设置」，切换到页签「角色管理」（不是「用户偏好」）。本课需要管理员权限；无权限时列表可能不可见。",
    "先只读查看用户角色列表（手机号、已分配角色、最近登录身份）。不要急于改权。",
    "确需授权时：在分配表单填写对方手机号、选择角色，按最小权限原则点击「分配并锁定」。避免一上来授予管理员。",
    "分配后要求对方重新登录，再让其打开对应菜单验证权限是否生效；需要收回时使用「解锁」或改派更低角色。",
    "你应能说明“改了谁、改成什么角色、如何验证”，并保证未扩大不必要权限。"
  ],
};

const COMPLETION_CHECKS: Record<string, string> = {
  "从工作台开始": "你能说清「待处理任务」数量，并能根据「最近活动」里一条记录的标题与状态说明下一步该去哪个模块。",
  "让 AI 办公助手帮你起草": "你得到一份草稿，已在结果区人工核对；未把未审内容直接外发。",
  "安排日程与会议": "测试日程出现在正确日期与时间；确认后已删除或明确保留，避免干扰真实提醒。",
  "处理邮件与审批": "「一键总结」结果能在原邮件正文中找到对应依据；未把未审回复直接外发。",
  "发起与跟进 OA 审批": "「我发起的」列表能看到新单据，且你能说清当前节点与状态。",
  "管理个人考勤": "你能在「今日汇总 / 今日打卡流水」核对结果，并知道实际上班打卡在小程序；异常时会走「补卡申请 / 异常申诉」。",
  "查看团队考勤": "你能打开「团队今日」并只解读权限范围内的异常项（或确认当日无异常）。",
  "审核考勤异常": "待审补卡或待审申诉的处理结果（通过/驳回）已保存，且可在列表回溯。",
  "处理审批待办": "单据已从「待我审批」更新，且「已处理」中意见与同意/驳回决定一致。",
  "配置和审核自动化流程": "「执行历史」中能看到本次输入、输出与最终状态，没有未解释的失败步骤。",
  "交办与跟进团队任务": "列表中出现该任务，经办人与状态正确；测试任务已验收关闭或已取消。",
  "让多 Agent 协同处理复杂任务": "「最终输出」可追溯到「协同时间线」中的子任务或资料来源，未把未验证结论直接对外使用。",
  "建立企业知识库": "问答答案引用了刚上传且状态为「解析完成」的文档，而不是无依据的泛泛回答。",
  "用 Excel Agent 处理表格": "「数据预览」与「Sheet 与基础统计」与原文件一致，且未改写覆盖原始文件。",
  "分析业务数据": "「提问」结果可在原表用相同条件复核出来。",
  "生成汇报 PPT": "导出前已逐页核对标题、数字与配图；未把未核实内容当正式汇报。",
  "使用浏览器调研 Agent": "每个拟采用结论都能回到「搜索结果 / 页面预览」中的公开来源链接验证。",
  "查看运营数据看板": "你能说清当前选中的是近 7/14/30 天哪一档，以及指标不能直接当经营结论。",
  "检查系统集成": "只对已授权连接做了检测，且「最近检测日志」无未处理异常。",
  "管理系统与权限": "角色变更遵循最小权限，并已安排对方重新登录验证。",
};

export function getTutorialInstructions(step: TutorialStep) {
  return SIMPLE_LESSONS[step.title] || ["打开对应功能页面。", step.firstAction, "检查操作结果是否符合预期。"];
}

export function getTutorialCompletion(title: string) {
  return COMPLETION_CHECKS[title] || "确认页面反馈和结果符合预期。";
}

export default function TutorialPage() {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const steps = useMemo(() => getRoleTutorialSteps(user?.permissions), [user?.permissions]);
  const [lesson, setLesson] = useState<TutorialStep | null>(null);
  const [completed, setCompleted] = useState<string[]>([]);
  const lessonSteps = lesson ? getTutorialInstructions(lesson) : [];
  const progressKey = `aioffice-tutorial-progress-v1:${user?.phone || "anonymous"}:${user?.role || "employee"}`;

  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(progressKey) || "[]");
      setCompleted(Array.isArray(saved) ? saved.filter((title): title is string => typeof title === "string") : []);
    } catch { setCompleted([]); }
  }, [progressKey]);

  const markComplete = (title: string) => {
    const next = completed.includes(title) ? completed.filter((item) => item !== title) : [...completed, title];
    setCompleted(next);
    localStorage.setItem(progressKey, JSON.stringify(next));
  };
  const completedCount = steps.filter((step) => completed.includes(step.title)).length;
  const progressPercent = steps.length ? Math.round((completedCount / steps.length) * 100) : 0;

  if (!user) return <Empty description="登录后即可查看你的专属教程" />;

  return (
    <div className="max-w-6xl mx-auto pb-10">
      <section className="rounded-3xl overflow-hidden bg-[#102247] text-white shadow-[0_18px_50px_rgba(16,34,71,.18)]">
        <div className="p-7 md:p-10 bg-[radial-gradient(circle_at_92%_12%,rgba(38,184,199,.45),transparent_25rem),linear-gradient(135deg,#102247,#1e4fb8)]">
          <div className="flex flex-wrap items-center gap-2 mb-5">
            <Tag color="cyan" className="!m-0 !border-0">角色专属学习中心</Tag>
            <Tag className="!m-0 !border-white/20 !bg-white/10 !text-white">{user.roleLabel}</Tag>
          </div>
          <div className="grid lg:grid-cols-[1fr_300px] gap-8 items-end">
            <div className="flex items-center gap-3">
              <div className="w-12 h-12 shrink-0 rounded-2xl bg-white/15 flex items-center justify-center text-2xl"><CompassOutlined /></div>
              <div>
                <h1 className="m-0 text-3xl md:text-4xl tracking-tight">从第一天开始用好 AIOFFICE</h1>
                <p className="mt-2 mb-0 text-blue-100">这里只展示你当前角色真正可以使用的功能，不需要一次记住全部系统。</p>
              </div>
            </div>
            <div className="rounded-2xl border border-white/15 bg-white/10 px-5 py-4">
              <div className="text-xs text-blue-100 mb-2">你的学习路线</div>
              <div className="text-3xl font-semibold">{steps.length} <span className="text-base font-normal">个功能场景</span></div>
              <div className="mt-3"><Progress percent={progressPercent} showInfo={false} strokeColor="#63e6e2" trailColor="rgba(255,255,255,.18)" /></div>
              <div className="mt-2 text-xs text-blue-100">已验证 {completedCount} / {steps.length} 项，本机自动保存进度</div>
            </div>
          </div>
        </div>
      </section>

      <section className="mt-6">
          <div className="flex items-end justify-between gap-4 mb-4"><div><div className="text-xs tracking-[.14em] font-semibold text-[#246bfe]">按顺序练习</div><h2 className="text-2xl text-slate-900 m-0 mt-1">你的功能上手清单</h2></div><span className="text-xs text-slate-500">每项均有完成标准，可随时继续</span></div>
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            {steps.map((step, index) => (
              <Card key={step.title} className="!rounded-2xl !border-[#e4e9f2] hover:!border-[#9bbcff] transition-colors h-full">
                <div className="flex flex-col h-full"><div className="flex gap-4"><div className={`w-10 h-10 shrink-0 rounded-xl flex items-center justify-center text-lg ${completed.includes(step.title) ? "bg-emerald-50 text-emerald-600" : "bg-[#edf3ff] text-[#2457e6]"}`}>{completed.includes(step.title) ? <CheckCircleFilled /> : step.icon}</div><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><span className="text-xs font-bold text-[#246bfe]">{String(index + 1).padStart(2, "0")}</span><h3 className="m-0 text-base text-slate-900">{step.title}</h3>{completed.includes(step.title) && <Tag color="success" className="!m-0">已验证</Tag>}</div><p className="my-2 text-sm leading-6 text-slate-600">{step.description}</p><div className="rounded-lg bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-600"><b className="text-slate-700">第一次这样做：</b>{step.firstAction}</div></div></div><Button type={completed.includes(step.title) ? "default" : "primary"} icon={<PlayCircleOutlined />} className="mt-4 self-start" onClick={() => setLesson(step)}>{completed.includes(step.title) ? "复习教程" : "查看教程"}</Button></div>
              </Card>
            ))}
          </div>
          <div className="mt-5 flex items-center gap-2 text-sm text-emerald-700"><CheckCircleFilled /> 每项完成后按标准勾选验证；进度仅保存在当前浏览器，可随时继续。</div>
      </section>
      <Modal
        open={Boolean(lesson)}
        title={lesson ? `${lesson.title} · 详细操作教程` : ""}
        onCancel={() => setLesson(null)}
        footer={
          lesson ? [
            <Button key="later" onClick={() => setLesson(null)}>稍后练习</Button>,
            <Button key="verify" type={completed.includes(lesson.title) ? "default" : "primary"} onClick={() => markComplete(lesson.title)}>{completed.includes(lesson.title) ? "撤销完成标记" : "我已按标准验证完成"}</Button>,
            <Button key="go" type="primary" icon={<PlayCircleOutlined />} onClick={() => { navigate(`${lesson.path}?tutorial=${encodeURIComponent(lesson.title)}`); setLesson(null); }}>进入功能并开启引导</Button>,
          ] : null
        }
      >
        {lesson && (
          <div className="pt-3">
                <p className="text-sm leading-6 text-slate-600 mb-5">请按提示逐项完成。每完成一项后再点“下一条”；如找不到按钮，先确认当前页签、所选知识库或账号权限是否正确。</p>
            <div className="space-y-4">
              <section className="rounded-xl border border-slate-200 px-4 py-3">
                <div className="text-sm font-semibold text-slate-900">这项功能是做什么的</div>
                <p className="mb-0 mt-2 text-sm leading-6 text-slate-600">{lesson.description}</p>
              </section>
              <section className="rounded-xl border border-[#dbe8ff] bg-[#f8fbff] px-4 py-3">
                <div className="text-sm font-semibold text-[#2457e6]">在页面内这样操作</div>
                <div className="mt-2 space-y-2 text-sm leading-6 text-slate-700">
                  {lessonSteps.map((instruction, index) => <div key={instruction} className="flex gap-2"><span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#dce9ff] text-[11px] font-bold text-[#2457e6]">{index + 1}</span><p className="m-0">{instruction}</p></div>)}
                </div>
              </section>
              <section className="rounded-xl border border-emerald-100 bg-emerald-50/60 px-4 py-3">
                <div className="text-sm font-semibold text-emerald-800">做完后如何确认</div>
                <p className="mb-0 mt-2 text-sm leading-6 text-slate-700">{getTutorialCompletion(lesson.title)}</p>
              </section>
            </div>
            <div className="mt-5 rounded-xl border border-[#dbe8ff] bg-[#f3f7ff] px-4 py-3 text-xs leading-5 text-slate-600">
              <b className="text-[#2457e6]">遇到问题：</b>先不要提交真实业务数据。可以关闭当前窗口，查看左侧“新手教程”中的其他说明，或确认是否拥有该功能权限。
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
