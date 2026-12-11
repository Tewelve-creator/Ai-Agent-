import { useCoachView } from "../../components/Layout/useCoachView";
import type {
  AttendanceSettings,
  DailyOut,
  MakeupOut,
  MonthSummary,
  RecordOut,
  ShiftOut,
  SiteOut,
  UserShiftDefault
} from "../../services/attendance";
import {
  createAppeal,
  createMakeup,
  createSite,
  deleteMakeup,
  downloadMonthlyExport,
  fetchAppeals,
  fetchAttendanceSettings,
  fetchAttendanceSummary,
  fetchAudit,
  fetchDailyList,
  fetchEvents,
  fetchMakeupList,
  fetchMonthlyReport,
  fetchShifts,
  fetchSites,
  fetchTeamToday,
  fetchTodayRecords,
  fetchUserShiftDefaults,
  reviewAppeal,
  reviewMakeup,
  clearUserShiftDefault,
  setUserShiftDefault,
  updateAttendanceSettings,
  updateShift,
  updateSite
} from "../../services/attendance";
import { hasPermission } from "../../constants/roles";
import { useAuthStore } from "../../stores/auth";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Card,
  Col,
  DatePicker,
  Descriptions,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Radio,
  Row,
  Select,
  Space,
  Statistic,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
  message
} from "antd";
import dayjs from "dayjs";
import { useMemo, useState } from "react";

const { Title, Text } = Typography;

function punchLabel(t: string) {
  return t === "out" ? "下班" : "上班";
}

function statusTag(r: RecordOut) {
  if (r.is_late || r.time_status === "late") return <Tag color="orange">迟到</Tag>;
  if (r.is_early_leave || r.time_status === "early_leave") return <Tag color="gold">早退</Tag>;
  if (r.time_status === "makeup") return <Tag color="purple">补卡</Tag>;
  return <Tag color="green">准时</Tag>;
}

function dailyStatusTag(status: string | undefined) {
  if (status === "complete") return <Tag color="green">完整</Tag>;
  if (status === "pending") return <Tag color="blue">进行中</Tag>;
  return <Tag>缺勤/无记录</Tag>;
}

function workdayLabel(days: number[] | undefined) {
  const map: Record<number, string> = {
    1: "一",
    2: "二",
    3: "三",
    4: "四",
    5: "五",
    6: "六",
    7: "日"
  };
  const list = (days?.length ? days : [1, 2, 3, 4, 5]).map((d) => map[d] || String(d));
  return `周${list.join("、")}`;
}

export default function AttendancePage() {
  const permissions = useAuthStore((s) => s.user?.permissions);
  const canReview = hasPermission(permissions, "attendance:review");
  const canTeam = hasPermission(permissions, "attendance:team");
  const canAdmin = hasPermission(permissions, "attendance:admin");
  const queryClient = useQueryClient();
  const [reportMonth, setReportMonth] = useState(dayjs().format("YYYY-MM"));
  const [teamDay, setTeamDay] = useState(dayjs().format("YYYY-MM-DD"));

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["attendance", "today-records"],
    queryFn: fetchTodayRecords,
    refetchInterval: 15_000
  });
  const { data: rules } = useQuery({
    queryKey: ["attendance", "settings"],
    queryFn: fetchAttendanceSettings
  });
  const { data: summary } = useQuery({
    queryKey: ["attendance", "summary"],
    queryFn: () => fetchAttendanceSummary(),
    refetchInterval: 15_000
  });
  const { data: dailyRows, isLoading: dailyLoading } = useQuery({
    queryKey: ["attendance", "daily-self"],
    queryFn: () => fetchDailyList({ scope: "self" })
  });
  const { data: myMakeup, refetch: refetchMakeup } = useQuery({
    queryKey: ["attendance", "makeup-self"],
    queryFn: () => fetchMakeupList({ scope: "self" })
  });
  const { data: pendingMakeup, refetch: refetchPending } = useQuery({
    queryKey: ["attendance", "makeup-pending"],
    queryFn: () => fetchMakeupList({ scope: "team", status: "pending" }),
    enabled: canReview
  });
  const { data: myAppeals, refetch: refetchAppeals } = useQuery({
    queryKey: ["attendance", "appeals-self"],
    queryFn: () => fetchAppeals({ scope: "self" })
  });
  const { data: pendingAppeals, refetch: refetchPendingAppeals } = useQuery({
    queryKey: ["attendance", "appeals-pending"],
    queryFn: () => fetchAppeals({ scope: "team", status: "pending" }),
    enabled: canReview
  });
  const { data: teamToday, isLoading: teamTodayLoading } = useQuery({
    queryKey: ["attendance", "team-today", teamDay],
    queryFn: () => fetchTeamToday({ day: teamDay }),
    enabled: canTeam,
    refetchInterval: 30_000
  });
  const { data: report, isLoading: reportLoading } = useQuery({
    queryKey: ["attendance", "report", reportMonth],
    queryFn: () => fetchMonthlyReport({ month: reportMonth, scope: "team" }),
    enabled: canTeam
  });
  const { data: shifts } = useQuery({
    queryKey: ["attendance", "shifts"],
    queryFn: fetchShifts,
    enabled: canAdmin
  });
  const { data: shiftDefaults, refetch: refetchShiftDefaults } = useQuery({
    queryKey: ["attendance", "shift-defaults"],
    queryFn: () => fetchUserShiftDefaults(100),
    enabled: canAdmin
  });
  const { data: sites, refetch: refetchSites } = useQuery({
    queryKey: ["attendance", "sites"],
    queryFn: fetchSites,
    enabled: canAdmin
  });
  const auditScope = canAdmin ? "org" : canReview ? "team" : "self";
  const { data: events } = useQuery({
    queryKey: ["attendance", "events", auditScope],
    queryFn: () => fetchEvents({ scope: auditScope, limit: 80 })
  });
  const { data: audits } = useQuery({
    queryKey: ["attendance", "audit", auditScope],
    queryFn: () => fetchAudit({ scope: auditScope, limit: 80 })
  });

  const createMut = useMutation({
    mutationFn: createMakeup,
    onSuccess: () => {
      message.success("补卡已提交");
      refetchMakeup();
      queryClient.invalidateQueries({ queryKey: ["attendance"] });
    },
    onError: (err: unknown) => {
      const ax = err as { response?: { data?: { detail?: string } } };
      message.error(ax.response?.data?.detail || "提交失败");
    }
  });

  const reviewMut = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      reviewMakeup(id, { approve }),
    onSuccess: () => {
      message.success("已处理");
      refetchPending();
      refetchMakeup();
      queryClient.invalidateQueries({ queryKey: ["attendance"] });
    },
    onError: (err: unknown) => {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(typeof detail === "string" ? detail : "审核失败");
    }
  });

  const deleteMakeupMut = useMutation({
    mutationFn: (id: string) => deleteMakeup(id),
    onSuccess: () => {
      message.success("已删除补卡申请");
      refetchPending();
      refetchMakeup();
      queryClient.invalidateQueries({ queryKey: ["attendance"] });
    },
    onError: (err: unknown) => {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(typeof detail === "string" ? detail : "删除失败");
    }
  });

  const appealMut = useMutation({
    mutationFn: createAppeal,
    onSuccess: () => {
      message.success("申诉已提交");
      refetchAppeals();
    },
    onError: () => message.error("申诉失败")
  });

  const appealReviewMut = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      reviewAppeal(id, { approve }),
    onSuccess: () => {
      message.success("申诉已处理");
      refetchPendingAppeals();
      refetchAppeals();
    },
    onError: () => message.error("审核失败")
  });

  const settingsMut = useMutation({
    mutationFn: updateAttendanceSettings,
    onSuccess: () => {
      message.success("规则已保存");
      queryClient.invalidateQueries({ queryKey: ["attendance", "settings"] });
    },
    onError: () => message.error("保存失败")
  });

  const shiftMut = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Partial<ShiftOut> }) => updateShift(id, patch),
    onSuccess: () => {
      message.success("班次已更新");
      queryClient.invalidateQueries({ queryKey: ["attendance", "shifts"] });
    },
    onError: () => message.error("更新失败")
  });

  const [shiftAssignForm] = Form.useForm<{
    phone: string;
    shift_id: string;
    effective_from?: dayjs.Dayjs;
  }>();

  const shiftAssignMut = useMutation({
    mutationFn: (v: { phone: string; shift_id: string; effective_from?: string }) =>
      setUserShiftDefault(v),
    onSuccess: (data) => {
      message.success(
        `已将 ${data.phone || "该员工"} 设为「${data.shift_name || data.shift_code}」（自 ${data.effective_from} 起）`
      );
      shiftAssignForm.resetFields(["phone"]);
      void refetchShiftDefaults();
      queryClient.invalidateQueries({ queryKey: ["attendance"] });
    },
    onError: (err: unknown) => {
      const ax = err as { response?: { data?: { detail?: string } } };
      message.error(typeof ax.response?.data?.detail === "string" ? ax.response.data.detail : "设置失败");
    }
  });

  const shiftClearMut = useMutation({
    mutationFn: (v: { phone?: string; owner_id?: string }) => clearUserShiftDefault(v),
    onSuccess: (data) => {
      message.success(
        data.deleted > 0
          ? `已清除 ${data.phone || "该员工"} 的按人班次（共 ${data.deleted} 条），恢复隐式标准班`
          : `${data.phone || "该员工"} 本无按人班次`
      );
      void refetchShiftDefaults();
      queryClient.invalidateQueries({ queryKey: ["attendance"] });
    },
    onError: (err: unknown) => {
      const ax = err as { response?: { data?: { detail?: string } } };
      message.error(typeof ax.response?.data?.detail === "string" ? ax.response.data.detail : "清除失败");
    }
  });

  const siteCreateMut = useMutation({
    mutationFn: createSite,
    onSuccess: () => {
      message.success("地点已添加");
      refetchSites();
    },
    onError: () => message.error("添加失败")
  });

  const siteUpdateMut = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Partial<SiteOut> }) => updateSite(id, patch),
    onSuccess: () => {
      message.success("地点已更新");
      refetchSites();
    },
    onError: () => message.error("更新失败")
  });

  const recordColumns = [
    {
      title: "时间",
      dataIndex: "punched_at",
      key: "punched_at",
      render: (v: string | null) => (v ? dayjs(v).format("YYYY-MM-DD HH:mm:ss") : "—")
    },
    {
      title: "类型",
      dataIndex: "punch_type",
      key: "punch_type",
      render: (v: string) => (
        <Tag color={v === "out" ? "blue" : "green"}>{punchLabel(v)}</Tag>
      )
    },
    {
      title: "状态",
      key: "time_status",
      render: (_: unknown, row: RecordOut) => statusTag(row)
    },
    {
      title: "距离(m)",
      dataIndex: "distance_m",
      key: "distance_m",
      render: (v: number) => (typeof v === "number" ? v.toFixed(0) : "—")
    }
  ];

  const dailyColumns = [
    { title: "日期", dataIndex: "work_day", key: "work_day" },
    {
      title: "班次",
      dataIndex: "shift_name",
      key: "shift_name",
      render: (v: string | null | undefined) => v || "—"
    },
    {
      title: "上班",
      dataIndex: "check_in_at",
      key: "check_in_at",
      render: (v: string | null | undefined, row: DailyOut) =>
        v ? `${dayjs(v).format("HH:mm")}${row.is_late ? ` 迟到${row.late_minutes}分` : ""}` : "—"
    },
    {
      title: "下班",
      dataIndex: "check_out_at",
      key: "check_out_at",
      render: (v: string | null | undefined, row: DailyOut) =>
        v
          ? `${dayjs(v).format("HH:mm")}${row.is_early_leave ? ` 早退${row.early_leave_minutes}分` : ""}`
          : "—"
    },
    {
      title: "工时",
      dataIndex: "work_minutes",
      key: "work_minutes",
      render: (v: number | null | undefined) => (v == null ? "—" : `${v} 分`)
    },
    {
      title: "状态",
      dataIndex: "status",
      key: "status",
      render: (v: string) => dailyStatusTag(v)
    }
  ];

  const makeupColumns = [
    { title: "日期", dataIndex: "work_day", key: "work_day" },
    {
      title: "类型",
      dataIndex: "punch_type",
      key: "punch_type",
      render: (v: string) => punchLabel(v)
    },
    { title: "理由", dataIndex: "reason", key: "reason", ellipsis: true },
    {
      title: "状态",
      dataIndex: "status",
      key: "status",
      render: (v: string) => {
        if (v === "approved") return <Tag color="green">已通过</Tag>;
        if (v === "rejected") return <Tag color="red">已驳回</Tag>;
        return <Tag color="blue">待审</Tag>;
      }
    },
    {
      title: "提交时间",
      dataIndex: "created_at",
      key: "created_at",
      render: (v: string | null | undefined) => (v ? dayjs(v).format("MM-DD HH:mm") : "—")
    }
  ];

  const [coachTab, setCoachTab] = useCoachView("/attendance", "today");

  const tabItems = useMemo(() => {
    const items = [
      {
        key: "today",
        label: "今日考勤",
        children: (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            {summary ? <SummaryCards today={summary.today} month={summary.month} /> : null}
            {rules ? <RulesCard rules={rules} shiftName={summary?.today?.shift_name} /> : null}
            <Card data-coach="attendance-records"
              size="small"
              title="今日打卡流水"
              extra={<a onClick={() => refetch()}>{isFetching ? "刷新中…" : "刷新"}</a>}
            >
              <Table
                rowKey="id"
                loading={isLoading}
                columns={recordColumns}
                dataSource={data ?? []}
                pagination={{ pageSize: 20 }}
              />
            </Card>
          </Space>
        )
      },
      {
        key: "mine",
        label: "我的考勤",
        children: (
          <Card size="small" title="本月日汇总">
            <Table
              rowKey={(r) => `${r.owner_id}-${r.work_day}`}
              loading={dailyLoading}
              columns={dailyColumns}
              dataSource={dailyRows ?? []}
              pagination={{ pageSize: 31 }}
            />
          </Card>
        )
      },
      {
        key: "makeup",
        label: "补卡申请",
        children: (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Card size="small" title="提交补卡">
              <Form
                layout="inline"
                onFinish={(vals) => {
                  const workDay = vals.work_day.format("YYYY-MM-DD");
                  const punchType = vals.punch_type as "in" | "out";
                  const typeLabel = punchType === "out" ? "下班" : "上班";
                  const hit = (myMakeup ?? []).find(
                    (m) =>
                      m.work_day === workDay &&
                      m.punch_type === punchType &&
                      (m.status === "pending" || m.status === "approved")
                  );
                  if (hit?.status === "pending") {
                    message.warning(`该日「${typeLabel}」已有待审补卡，请勿重复提交`);
                    return;
                  }
                  if (hit?.status === "approved") {
                    message.warning(`该日「${typeLabel}」补卡已通过，无需再次申请`);
                    return;
                  }
                  createMut.mutate({
                    work_day: workDay,
                    punch_type: punchType,
                    reason: vals.reason || ""
                  });
                }}
                initialValues={{ punch_type: "in", work_day: dayjs() }}
              >
                <Form.Item name="work_day" label="日期" rules={[{ required: true }]}>
                  <DatePicker />
                </Form.Item>
                <Form.Item name="punch_type" label="类型" rules={[{ required: true }]}>
                  <Radio.Group
                    options={[
                      { label: "上班", value: "in" },
                      { label: "下班", value: "out" }
                    ]}
                  />
                </Form.Item>
                <Form.Item name="reason" label="理由" rules={[{ required: true, min: 2, message: "请填写理由" }]}>
                  <Input placeholder="忘记打卡 / 设备异常…" style={{ width: 240 }} />
                </Form.Item>
                <Form.Item>
                  <Button type="primary" htmlType="submit" loading={createMut.isPending}>
                    提交
                  </Button>
                </Form.Item>
              </Form>
            </Card>
            <Card size="small" title="我的补卡记录">
              <Table
                rowKey="id"
                columns={[
                  ...makeupColumns,
                  ...(canAdmin
                    ? [
                        {
                          title: "操作",
                          key: "admin_actions",
                          render: (_: unknown, row: MakeupOut) => (
                            <Button
                              size="small"
                              danger
                              loading={deleteMakeupMut.isPending}
                              onClick={() => {
                                Modal.confirm({
                                  title: "删除补卡申请？",
                                  content: "仅管理员可删除自己的补卡申请；已通过的打卡流水不会因此回滚。",
                                  okText: "删除",
                                  okButtonProps: { danger: true },
                                  onOk: () => deleteMakeupMut.mutateAsync(row.id)
                                });
                              }}
                            >
                              删除
                            </Button>
                          )
                        }
                      ]
                    : [])
                ]}
                dataSource={myMakeup ?? []}
                pagination={{ pageSize: 10 }}
              />
            </Card>
            {canReview ? (
              <Card data-coach="attendance-review" size="small" title="待审补卡（HR/管理员）">
                <Table
                  rowKey="id"
                  dataSource={pendingMakeup ?? []}
                  columns={[
                    ...makeupColumns,
                    {
                      title: "操作",
                      key: "actions",
                      render: (_: unknown, row: MakeupOut) => (
                        <Space>
                          <Button
                            size="small"
                            type="primary"
                            loading={reviewMut.isPending}
                            onClick={() => reviewMut.mutate({ id: row.id, approve: true })}
                          >
                            通过
                          </Button>
                          <Button
                            size="small"
                            danger
                            loading={reviewMut.isPending}
                            onClick={() => reviewMut.mutate({ id: row.id, approve: false })}
                          >
                            驳回
                          </Button>
                        </Space>
                      )
                    }
                  ]}
                  pagination={{ pageSize: 10 }}
                />
              </Card>
            ) : null}
          </Space>
        )
      },
      {
        key: "appeal",
        label: "异常申诉",
        children: (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Card size="small" title="提交申诉">
              <Form
                layout="inline"
                onFinish={(vals) =>
                  appealMut.mutate({
                    work_day: vals.work_day.format("YYYY-MM-DD"),
                    reason: vals.reason || ""
                  })
                }
                initialValues={{ work_day: dayjs() }}
              >
                <Form.Item name="work_day" label="日期" rules={[{ required: true }]}>
                  <DatePicker />
                </Form.Item>
                <Form.Item name="reason" label="说明" rules={[{ required: true, min: 2, message: "请填写说明" }]}>
                  <Input placeholder="GPS 误判 / 人脸失败说明…" style={{ width: 280 }} />
                </Form.Item>
                <Form.Item>
                  <Button type="primary" htmlType="submit" loading={appealMut.isPending}>
                    提交
                  </Button>
                </Form.Item>
              </Form>
            </Card>
            <Card size="small" title="我的申诉">
              <Table
                rowKey="id"
                dataSource={myAppeals ?? []}
                columns={[
                  { title: "日期", dataIndex: "work_day", key: "work_day" },
                  { title: "说明", dataIndex: "reason", key: "reason", ellipsis: true },
                  {
                    title: "状态",
                    dataIndex: "status",
                    key: "status",
                    render: (v: string) => {
                      if (v === "approved") return <Tag color="green">已通过</Tag>;
                      if (v === "rejected") return <Tag color="red">已驳回</Tag>;
                      return <Tag color="blue">待审</Tag>;
                    }
                  }
                ]}
                pagination={{ pageSize: 10 }}
              />
            </Card>
            {canReview ? (
              <Card data-coach="attendance-appeal" size="small" title="待审申诉">
                <Table
                  rowKey="id"
                  dataSource={pendingAppeals ?? []}
                  columns={[
                    { title: "员工", dataIndex: "owner_id", key: "owner_id", ellipsis: true },
                    { title: "日期", dataIndex: "work_day", key: "work_day" },
                    { title: "说明", dataIndex: "reason", key: "reason", ellipsis: true },
                    {
                      title: "操作",
                      key: "actions",
                      render: (_: unknown, row: { id: string }) => (
                        <Space>
                          <Button
                            size="small"
                            type="primary"
                            onClick={() => appealReviewMut.mutate({ id: row.id, approve: true })}
                          >
                            通过
                          </Button>
                          <Button
                            size="small"
                            danger
                            onClick={() => appealReviewMut.mutate({ id: row.id, approve: false })}
                          >
                            驳回
                          </Button>
                        </Space>
                      )
                    }
                  ]}
                  pagination={{ pageSize: 10 }}
                />
              </Card>
            ) : null}
          </Space>
        )
      }
    ];

    if (canTeam) {
      items.push({
        key: "team-today",
        label: "团队今日",
        children: (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Card data-coach="attendance-team"
              size="small"
              title={
                teamToday?.department
                  ? `本部门今日打卡 · ${teamToday.department.name}`
                  : "本部门今日打卡"
              }
              extra={
                <DatePicker data-coach="attendance-day"
                  value={dayjs(teamDay)}
                  onChange={(d) => d && setTeamDay(d.format("YYYY-MM-DD"))}
                  allowClear={false}
                />
              }
            >
              {teamToday?.hint ? (
                <Empty description={teamToday.hint || "请管理员在设置中配置部门"} />
              ) : null}
              <Row gutter={16} style={{ marginBottom: 16 }}>
                <Col span={4}>
                  <Statistic title="人数" value={teamToday?.total ?? 0} />
                </Col>
                <Col span={4}>
                  <Statistic title="完整" value={teamToday?.complete_count ?? 0} />
                </Col>
                <Col span={4}>
                  <Statistic title="进行中" value={teamToday?.pending_count ?? 0} />
                </Col>
                <Col span={4}>
                  <Statistic title="迟到" value={teamToday?.late_count ?? 0} />
                </Col>
                <Col span={4}>
                  <Statistic title="早退" value={teamToday?.early_leave_count ?? 0} />
                </Col>
                <Col span={4}>
                  <Statistic title="缺勤" value={teamToday?.absent_count ?? 0} />
                </Col>
              </Row>
              <Table
                rowKey={(r) => r.display_id || r.owner_id || r.phone_tail}
                loading={teamTodayLoading}
                locale={{
                  emptyText: teamToday?.hint || "暂无部门成员，请管理员在设置中配置部门"
                }}
                columns={[
                  {
                    title: "手机尾号",
                    dataIndex: "phone_tail",
                    width: 100,
                    render: (v: string) => (v ? `****${v}` : "—")
                  },
                  {
                    title: "标识",
                    dataIndex: "display_id",
                    width: 120,
                    ellipsis: true,
                    render: (v: string | undefined, row) => v || row.owner_id || "—"
                  },
                  {
                    title: "上班",
                    dataIndex: "check_in",
                    render: (v: string | null, row) => (
                      <Space size={4}>
                        <span>{v ? dayjs(v).format("HH:mm:ss") : "—"}</span>
                        {row.check_in_source === "makeup" ? <Tag color="purple">补卡</Tag> : null}
                        {row.is_late ? <Tag color="orange">迟到</Tag> : null}
                      </Space>
                    )
                  },
                  {
                    title: "下班",
                    dataIndex: "check_out",
                    render: (v: string | null, row) => (
                      <Space size={4}>
                        <span>{v ? dayjs(v).format("HH:mm:ss") : "—"}</span>
                        {row.check_out_source === "makeup" ? <Tag color="purple">补卡</Tag> : null}
                        {row.is_early_leave ? <Tag color="gold">早退</Tag> : null}
                      </Space>
                    )
                  },
                  {
                    title: "状态",
                    dataIndex: "status",
                    width: 110,
                    render: (s: string) => dailyStatusTag(s)
                  },
                  { title: "班次", dataIndex: "shift_name", width: 100 }
                ]}
                dataSource={teamToday?.items ?? []}
                pagination={{ pageSize: 20 }}
              />
            </Card>
          </Space>
        )
      });
      items.push({
        key: "team",
        label: "团队统计",
        children: (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Card
              size="small"
              title="月度团队报表（按本部门过滤）"
              extra={
                <Space>
                  <DatePicker
                    picker="month"
                    value={dayjs(reportMonth + "-01")}
                    onChange={(d) => d && setReportMonth(d.format("YYYY-MM"))}
                  />
                  <Button
                    onClick={() =>
                      downloadMonthlyExport({ month: reportMonth, scope: "team", fmt: "csv" })
                    }
                  >
                    导出 CSV
                  </Button>
                  <Button
                    onClick={() =>
                      downloadMonthlyExport({ month: reportMonth, scope: "team", fmt: "xlsx" }).catch(
                        () => message.error("导出 xlsx 失败（需 pandas）")
                      )
                    }
                  >
                    导出 Excel
                  </Button>
                </Space>
              }
            >
              <Row gutter={16} style={{ marginBottom: 16 }}>
                <Col span={6}>
                  <Statistic title="记录行" value={report?.total_rows ?? 0} />
                </Col>
                <Col span={6}>
                  <Statistic title="完整天" value={report?.complete_days ?? 0} />
                </Col>
                <Col span={6}>
                  <Statistic title="迟到天" value={report?.late_days ?? 0} />
                </Col>
                <Col span={6}>
                  <Statistic title="缺勤天" value={report?.absent_days ?? 0} />
                </Col>
              </Row>
              <Table<DailyOut>
                rowKey={(r) => `${r.display_id || r.owner_id}-${r.work_day}`}
                loading={reportLoading}
                columns={[
                  {
                    title: "员工",
                    key: "who",
                    ellipsis: true,
                    render: (_: unknown, row: { display_id?: string; owner_id?: string }) =>
                      row.display_id || row.owner_id || "—"
                  },
                  ...dailyColumns
                ]}
                dataSource={report?.rows ?? []}
                pagination={{ pageSize: 20 }}
              />
            </Card>
          </Space>
        )
      });
    }

    if (canAdmin) {
      items.push({
        key: "config",
        label: "考勤配置",
        children: (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Card size="small" title="组织规则">
              {rules ? (
                <Form
                  layout="vertical"
                  initialValues={rules}
                  key={rules.id}
                  onFinish={(vals) => settingsMut.mutate(vals)}
                >
                  <Row gutter={16}>
                    <Col span={8}>
                      <Form.Item name="name" label="规则名称">
                        <Input />
                      </Form.Item>
                    </Col>
                    <Col span={8}>
                      <Form.Item
                        name="timezone"
                        label="时区"
                        extra="北京标准时间（中国标准时间 UTC+8），IANA 标识为 Asia/Shanghai"
                        initialValue="Asia/Shanghai"
                      >
                        <Select
                          options={[
                            { value: "Asia/Shanghai", label: "北京时间 Asia/Shanghai (UTC+8)" }
                          ]}
                        />
                      </Form.Item>
                    </Col>
                    <Col span={8}>
                      <Form.Item name="enabled" label="启用" valuePropName="checked">
                        <Switch />
                      </Form.Item>
                    </Col>
                    <Col span={6}>
                      <Form.Item name="work_start" label="上班">
                        <Input placeholder="09:00" />
                      </Form.Item>
                    </Col>
                    <Col span={6}>
                      <Form.Item name="work_end" label="下班">
                        <Input placeholder="18:00" />
                      </Form.Item>
                    </Col>
                    <Col span={6}>
                      <Form.Item name="late_grace_minutes" label="迟到宽限(分)">
                        <InputNumber style={{ width: "100%" }} min={0} />
                      </Form.Item>
                    </Col>
                    <Col span={6}>
                      <Form.Item name="early_leave_grace_minutes" label="早退宽限(分)">
                        <InputNumber style={{ width: "100%" }} min={0} />
                      </Form.Item>
                    </Col>
                  </Row>
                  <Button type="primary" htmlType="submit" loading={settingsMut.isPending}>
                    保存规则
                  </Button>
                </Form>
              ) : null}
            </Card>
            <Card size="small" title="班次">
              <Table
                rowKey="id"
                dataSource={shifts ?? []}
                pagination={false}
                columns={[
                  { title: "代码", dataIndex: "code", key: "code" },
                  { title: "名称", dataIndex: "name", key: "name" },
                  { title: "上班", dataIndex: "work_start", key: "work_start" },
                  { title: "下班", dataIndex: "work_end", key: "work_end" },
                  {
                    title: "启用",
                    dataIndex: "enabled",
                    key: "enabled",
                    render: (v: boolean, row: ShiftOut) => (
                      <Switch
                        checked={v}
                        onChange={(checked) =>
                          shiftMut.mutate({ id: row.id, patch: { enabled: checked } })
                        }
                      />
                    )
                  },
                  {
                    title: "宽限",
                    key: "grace",
                    render: (_: unknown, row: ShiftOut) => (
                      <Button
                        size="small"
                        onClick={() =>
                          shiftMut.mutate({
                            id: row.id,
                            patch: { late_grace_minutes: (row.late_grace_minutes || 0) + 5 }
                          })
                        }
                      >
                        迟到宽限 +5
                      </Button>
                    )
                  }
                ]}
              />
            </Card>
            <Card size="small" title="按人设置默认班次">
              <Alert
                type="info"
                showIcon
                className="!mb-3"
                message="仅可对组织架构中的员工设班。列表只显示组织成员。未单独设置的默认走「标准班」。默认禁止回填过去生效日；清除后恢复隐式标准班。"
              />
              <Form
                form={shiftAssignForm}
                layout="inline"
                className="!mb-3"
                initialValues={{ effective_from: dayjs() }}
                onFinish={(vals) => {
                  const phone = String(vals.phone || "").trim();
                  if (!/^1[3-9]\d{9}$/.test(phone)) {
                    message.error("请输入 11 位手机号");
                    return;
                  }
                  shiftAssignMut.mutate({
                    phone,
                    shift_id: vals.shift_id,
                    effective_from: vals.effective_from
                      ? vals.effective_from.format("YYYY-MM-DD")
                      : undefined
                  });
                }}
              >
                <Form.Item
                  name="phone"
                  rules={[
                    { required: true, message: "手机号" },
                    { pattern: /^1[3-9]\d{9}$/, message: "11 位手机号" }
                  ]}
                >
                  <Input placeholder="员工手机号" style={{ width: 150 }} maxLength={11} />
                </Form.Item>
                <Form.Item name="shift_id" rules={[{ required: true, message: "选择班次" }]}>
                  <Select
                    placeholder="班次"
                    style={{ width: 160 }}
                    options={(shifts ?? [])
                      .filter((s) => s.enabled)
                      .map((s) => ({
                        value: s.id,
                        label: `${s.name}（${s.work_start}-${s.work_end}）`
                      }))}
                  />
                </Form.Item>
                <Form.Item name="effective_from" label="生效日">
                  <DatePicker
                    allowClear={false}
                    disabledDate={(d) => !!d && d.isBefore(dayjs(), "day")}
                  />
                </Form.Item>
                <Form.Item>
                  <Button type="primary" htmlType="submit" loading={shiftAssignMut.isPending}>
                    保存员工班次
                  </Button>
                </Form.Item>
              </Form>
              <Table
                rowKey="id"
                size="small"
                pagination={{ pageSize: 8 }}
                dataSource={shiftDefaults ?? []}
                locale={{ emptyText: "暂无按人配置，全部走标准班" }}
                columns={[
                  {
                    title: "手机号",
                    dataIndex: "phone",
                    width: 130,
                    render: (v: string | null | undefined, row: UserShiftDefault) =>
                      v || (
                        <Text type="secondary">
                          {(row.owner_id || "").slice(0, 8) || "—"}…
                        </Text>
                      )
                  },
                  {
                    title: "班次",
                    key: "shift",
                    render: (_: unknown, row: UserShiftDefault) =>
                      row.shift_name || row.shift_code || row.shift_id
                  },
                  { title: "生效日", dataIndex: "effective_from", width: 120 },
                  {
                    title: "状态",
                    key: "status",
                    width: 100,
                    render: (_: unknown, row: UserShiftDefault) =>
                      row.is_current === false ? (
                        <Tag color="gold">待生效</Tag>
                      ) : (
                        <Tag color="green">已生效</Tag>
                      )
                  },
                  {
                    title: "操作",
                    key: "actions",
                    width: 100,
                    render: (_: unknown, row: UserShiftDefault) => (
                      <Button
                        type="link"
                        danger
                        size="small"
                        loading={shiftClearMut.isPending}
                        onClick={() => {
                          const label = row.phone || "该员工";
                          Modal.confirm({
                            title: "清除按人班次？",
                            content: `将删除 ${label} 的全部按人班次配置，恢复隐式标准班。历史打卡不受影响。`,
                            okText: "清除",
                            okType: "danger",
                            cancelText: "取消",
                            onOk: () =>
                              shiftClearMut.mutateAsync(
                                row.phone
                                  ? { phone: row.phone }
                                  : { owner_id: row.owner_id }
                              )
                          });
                        }}
                      >
                        清除
                      </Button>
                    )
                  }
                ]}
              />
            </Card>
            <Card size="small" title="电子围栏">
              <Form
                layout="inline"
                style={{ marginBottom: 12 }}
                onFinish={(vals) =>
                  siteCreateMut.mutate({
                    name: vals.name,
                    lat: Number(vals.lat),
                    lng: Number(vals.lng),
                    radius_m: Number(vals.radius_m || 500)
                  })
                }
                initialValues={{ name: "新办公点", radius_m: 500 }}
              >
                <Form.Item name="name" rules={[{ required: true }]}>
                  <Input placeholder="名称" />
                </Form.Item>
                <Form.Item name="lat" rules={[{ required: true }]}>
                  <InputNumber placeholder="纬度" step={0.0001} />
                </Form.Item>
                <Form.Item name="lng" rules={[{ required: true }]}>
                  <InputNumber placeholder="经度" step={0.0001} />
                </Form.Item>
                <Form.Item name="radius_m">
                  <InputNumber placeholder="半径(m)" min={50} />
                </Form.Item>
                <Form.Item>
                  <Button type="primary" htmlType="submit" loading={siteCreateMut.isPending}>
                    添加
                  </Button>
                </Form.Item>
              </Form>
              <Table
                rowKey="id"
                dataSource={sites ?? []}
                pagination={false}
                columns={[
                  { title: "名称", dataIndex: "name", key: "name" },
                  { title: "纬度", dataIndex: "lat", key: "lat" },
                  { title: "经度", dataIndex: "lng", key: "lng" },
                  { title: "半径(m)", dataIndex: "radius_m", key: "radius_m" },
                  {
                    title: "启用",
                    dataIndex: "enabled",
                    key: "enabled",
                    render: (v: boolean, row: SiteOut) => (
                      <Switch
                        checked={v}
                        onChange={(checked) =>
                          siteUpdateMut.mutate({ id: row.id, patch: { enabled: checked } })
                        }
                      />
                    )
                  }
                ]}
              />
            </Card>
          </Space>
        )
      });
    }

    items.push({
      key: "audit",
      label: "审计日志",
      children: (
        <Space direction="vertical" size={16} style={{ width: "100%" }}>
          <Card size="small" title={`事件（scope=${auditScope}）`}>
            <Table
              rowKey="id"
              dataSource={events ?? []}
              columns={[
                {
                  title: "时间",
                  dataIndex: "created_at",
                  key: "created_at",
                  render: (v: string | null | undefined) =>
                    v ? dayjs(v).format("MM-DD HH:mm:ss") : "—"
                },
                { title: "类型", dataIndex: "event_type", key: "event_type" },
                { title: "打卡", dataIndex: "punch_type", key: "punch_type" },
                { title: "员工", dataIndex: "owner_id", key: "owner_id", ellipsis: true }
              ]}
              pagination={{ pageSize: 15 }}
            />
          </Card>
          <Card size="small" title="审计">
            <Table
              rowKey="id"
              dataSource={audits ?? []}
              columns={[
                {
                  title: "时间",
                  dataIndex: "created_at",
                  key: "created_at",
                  render: (v: string | null | undefined) =>
                    v ? dayjs(v).format("MM-DD HH:mm:ss") : "—"
                },
                { title: "动作", dataIndex: "action", key: "action" },
                { title: "结果", dataIndex: "outcome", key: "outcome" },
                { title: "原因码", dataIndex: "reason_code", key: "reason_code" },
                { title: "说明", dataIndex: "reason_message", key: "reason_message", ellipsis: true }
              ]}
              pagination={{ pageSize: 15 }}
            />
          </Card>
        </Space>
      )
    });

    return items;
  }, [
    summary,
    rules,
    data,
    isLoading,
    isFetching,
    dailyRows,
    dailyLoading,
    myMakeup,
    pendingMakeup,
    canReview,
    canTeam,
    canAdmin,
    myAppeals,
    pendingAppeals,
    teamToday,
    teamTodayLoading,
    teamDay,
    report,
    reportMonth,
    reportLoading,
    shifts,
    sites,
    events,
    audits,
    auditScope,
    createMut.isPending,
    reviewMut.isPending,
    deleteMakeupMut.isPending,
    appealMut.isPending,
    settingsMut.isPending,
    siteCreateMut.isPending
  ]);

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <div>
        <Title level={3} style={{ marginBottom: 4 }}>
          考勤中心
        </Title>
        <Text type="secondary">
          今日 · 我的 · 补卡/申诉 ·{canTeam ? " 团队今日 · 团队统计 ·" : ""}
          {canAdmin ? " 配置 ·" : ""} 审计
        </Text>
      </div>
      <Tabs activeKey={coachTab} onChange={setCoachTab} items={tabItems} />
    </Space>
  );
}

function SummaryCards({ today, month }: { today: DailyOut; month: MonthSummary }) {
  return (
    <Row gutter={[12, 12]}>
      <Col xs={24} md={12}>
        <Card data-coach="attendance-summary" size="small" title="今日汇总">
          <Space direction="vertical" size={8} style={{ width: "100%" }}>
            <div>
              班次：{today.shift_name || "标准班"} {dailyStatusTag(today.status)}
            </div>
            <Descriptions size="small" column={2}>
              <Descriptions.Item label="上班">
                {today.check_in_at ? dayjs(today.check_in_at).format("HH:mm:ss") : "—"}
                {today.is_late ? `（迟到 ${today.late_minutes} 分）` : ""}
              </Descriptions.Item>
              <Descriptions.Item label="下班">
                {today.check_out_at ? dayjs(today.check_out_at).format("HH:mm:ss") : "—"}
                {today.is_early_leave ? `（早退 ${today.early_leave_minutes} 分）` : ""}
              </Descriptions.Item>
              <Descriptions.Item label="工时">
                {today.work_minutes == null ? "—" : `${today.work_minutes} 分钟`}
              </Descriptions.Item>
            </Descriptions>
          </Space>
        </Card>
      </Col>
      <Col xs={24} md={12}>
        <Card size="small" title={`本月 ${month.year_month}`}>
          <Row gutter={16}>
            <Col span={8}>
              <Statistic title="迟到天" value={month.late_days} />
            </Col>
            <Col span={8}>
              <Statistic title="早退天" value={month.early_leave_days} />
            </Col>
            <Col span={8}>
              <Statistic title="完整天" value={month.complete_days} />
            </Col>
          </Row>
        </Card>
      </Col>
    </Row>
  );
}

function RulesCard({
  rules,
  shiftName
}: {
  rules: AttendanceSettings;
  shiftName?: string | null;
}) {
  return (
    <Card data-coach="attendance-rules" size="small" title={shiftName ? `生效班次：${shiftName}` : rules.name || "考勤规则"}>
      <Descriptions size="small" column={{ xs: 1, sm: 2, md: 3 }}>
        <Descriptions.Item label="工作日">{workdayLabel(rules.workdays)}</Descriptions.Item>
        <Descriptions.Item label="上班时间">{rules.work_start}</Descriptions.Item>
        <Descriptions.Item label="下班时间">{rules.work_end}</Descriptions.Item>
        <Descriptions.Item label="迟到宽限">{rules.late_grace_minutes} 分钟</Descriptions.Item>
        <Descriptions.Item label="上班窗口">
          {rules.punch_in_window_start} ～ {rules.punch_in_window_end}
        </Descriptions.Item>
        <Descriptions.Item label="下班窗口">
          {rules.punch_out_window_start} ～ {rules.punch_out_window_end}
        </Descriptions.Item>
      </Descriptions>
    </Card>
  );
}
