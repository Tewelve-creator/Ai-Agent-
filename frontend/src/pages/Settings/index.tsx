import { useCoachView } from "../../components/Layout/useCoachView";
import { PageBody, PageHeader, PageShell } from "../../components/Layout/PageShell";
import { ReloadOutlined, SaveOutlined, UserSwitchOutlined } from "@ant-design/icons";
import {
  fetchSystemSettings,
  fetchUserSettings,
  reloadSystemSettings,
  updateRuntimeFeatures,
  type UserSettings,
} from "../../services/settings";
import {
  assignUserRole,
  fetchRbacUsers,
  fetchRoleCatalog,
  type RbacUserRow,
} from "../../services/auth";
import {
  createDepartment,
  fetchDepartmentMembers,
  fetchDepartments,
  replaceDepartmentMembers,
  type OrgDepartment,
  type OrgMember,
} from "../../services/org";
import { useUserPrefsStore } from "../../stores/userPrefs";
import { useAuthStore } from "../../stores/auth";
import { hasPermission } from "../../constants/roles";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  App as AntdApp,
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Descriptions,
  Empty,
  Form,
  Input,
  Row,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Typography,
} from "antd";

const moduleOptions = [
  { label: "首页", value: "/home" },
  { label: "办公助手", value: "/assistant" },
  { label: "知识库 RAG", value: "/rag" },
  { label: "数据分析", value: "/data" },
  { label: "数据可视化", value: "/viz" },
  { label: "系统集成", value: "/integration" },
  { label: "工作流", value: "/workflow" },
  { label: "OA 审批", value: "/oa" },
  { label: "日程", value: "/calendar" },
];

export default function SettingsPage() {
  const { message } = AntdApp.useApp();
  const queryClient = useQueryClient();
  const applyPrefs = useUserPrefsStore((s) => s.apply);
  const permissions = useAuthStore((s) => s.user?.permissions);
  const canManageRoles = hasPermission(permissions, "admin:roles");
  const [form] = Form.useForm<UserSettings>();
  const [featureForm] = Form.useForm<{ browser_use_playwright: boolean; auth_demo_echo_code: boolean }>();
  const [assignForm] = Form.useForm<{ phone: string; role?: string }>();
  const [deptForm] = Form.useForm<{ name: string; code: string }>();
  const [memberForm] = Form.useForm<{ phone: string; is_manager: boolean }>();
  const [selectedDeptId, setSelectedDeptId] = useState<string | null>(null);
  const [draftMembers, setDraftMembers] = useState<OrgMember[]>([]);

  const systemQuery = useQuery({ queryKey: ["settings-system"], queryFn: fetchSystemSettings });
  const userQuery = useQuery({ queryKey: ["settings-user"], queryFn: fetchUserSettings });
  const rolesQuery = useQuery({
    queryKey: ["rbac-users"],
    queryFn: fetchRbacUsers,
    enabled: canManageRoles,
  });
  const catalogQuery = useQuery({
    queryKey: ["rbac-catalog"],
    queryFn: fetchRoleCatalog,
    enabled: canManageRoles,
  });
  const deptsQuery = useQuery({
    queryKey: ["org-departments"],
    queryFn: fetchDepartments,
    enabled: canManageRoles,
  });
  const membersQuery = useQuery({
    queryKey: ["org-members", selectedDeptId],
    queryFn: () => fetchDepartmentMembers(selectedDeptId!),
    enabled: canManageRoles && !!selectedDeptId,
  });

  useEffect(() => {
    if (userQuery.data) form.setFieldsValue(userQuery.data);
  }, [userQuery.data, form]);

  useEffect(() => {
    if (membersQuery.data) setDraftMembers(membersQuery.data);
  }, [membersQuery.data]);

  useEffect(() => {
    const list = deptsQuery.data || [];
    if (!selectedDeptId && list.length > 0) setSelectedDeptId(list[0].id);
  }, [deptsQuery.data, selectedDeptId]);
  useEffect(() => {
    const f = systemQuery.data?.features;
    if (f) {
      featureForm.setFieldsValue({
        browser_use_playwright: f.browser_use_playwright,
        auth_demo_echo_code: f.auth_demo_echo_code,
      });
    }
  }, [systemQuery.data, featureForm]);

  const saveMut = useMutation({
    mutationFn: (values: UserSettings) => applyPrefs(values),
    onSuccess: () => {
      message.success("偏好已保存并生效");
      queryClient.invalidateQueries({ queryKey: ["settings-user"] });
    },
    onError: () => message.error("保存失败"),
  });

  const featureMut = useMutation({
    mutationFn: updateRuntimeFeatures,
    onSuccess: () => {
      message.success("功能开关已更新");
      systemQuery.refetch();
    },
    onError: () => message.error("更新失败"),
  });

  const reloadMut = useMutation({
    mutationFn: reloadSystemSettings,
    onSuccess: () => {
      message.success("系统配置已重新加载");
      systemQuery.refetch();
    },
    onError: (err: unknown) => {
      const status = (err as { response?: { status?: number; data?: { detail?: string } } })?.response
        ?.status;
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      if (status === 401) {
        message.error("登录已失效，请重新登录后再重载配置");
        return;
      }
      if (status === 403) {
        message.error(
          typeof detail === "string" ? detail : "当前角色无权重载配置，请使用管理员身份登录"
        );
        return;
      }
      message.error(typeof detail === "string" ? detail : "重新加载失败");
    },
  });

  const assignMut = useMutation({
    mutationFn: (v: { phone: string; role?: string }) =>
      assignUserRole(v.phone.trim(), v.role || null),
    onSuccess: (data) => {
      message.success(
        data.role_locked
          ? `已锁定 ${data.phone} 为「${data.role_label}」`
          : `已清除 ${data.phone} 的角色锁定`
      );
      assignForm.resetFields();
      void queryClient.invalidateQueries({ queryKey: ["rbac-users"] });
    },
    onError: (err: unknown) => {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(typeof detail === "string" ? detail : "分配失败");
    },
  });

  const createDeptMut = useMutation({
    mutationFn: (v: { name: string; code: string }) =>
      createDepartment({ name: v.name.trim(), code: v.code.trim() }),
    onSuccess: (row) => {
      message.success(`已创建部门「${row.name}」`);
      deptForm.resetFields();
      setSelectedDeptId(row.id);
      void queryClient.invalidateQueries({ queryKey: ["org-departments"] });
    },
    onError: (err: unknown) => {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(typeof detail === "string" ? detail : "创建失败");
    },
  });

  const saveMembersMut = useMutation({
    mutationFn: () => {
      const payload = draftMembers.map((m) => ({
        phone: m.phone || "",
        is_manager: m.is_manager,
      }));
      const confirmEmpty = payload.length === 0;
      if (confirmEmpty && !window.confirm("确认清空该部门全部成员？")) {
        return Promise.reject(new Error("cancelled"));
      }
      return replaceDepartmentMembers(selectedDeptId!, payload, {
        confirm_empty: confirmEmpty,
      });
    },
    onSuccess: (result) => {
      const warnings = result?.role_sync_warnings || [];
      if (warnings.length) {
        message.warning(
          `部门成员已保存；角色联动：${warnings.map((w) => w.message).join("；")}`
        );
      } else {
        message.success(
          result?.role_sync_applied
            ? "部门成员已保存（部门经理角色已联动）"
            : "部门成员已保存"
        );
      }
      void queryClient.invalidateQueries({ queryKey: ["org-members", selectedDeptId] });
      void queryClient.invalidateQueries({ queryKey: ["rbac-users"] });
    },
    onError: (err: unknown) => {
      if (err instanceof Error && err.message === "cancelled") return;
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(typeof detail === "string" ? detail : "保存失败");
    },
  });

  const sys = systemQuery.data;

  const roleColumns = [
    { title: "手机号", dataIndex: "phone", width: 140 },
    {
      title: "已分配角色",
      dataIndex: "role_label",
      width: 120,
      render: (v: string | null, row: RbacUserRow) =>
        row.role_locked ? v || row.role : <Typography.Text type="secondary">未锁定</Typography.Text>,
    },
    {
      title: "最近登录身份",
      dataIndex: "last_role_label",
      width: 120,
      render: (v: string | null) => v || "—",
    },
    {
      title: "最近登录",
      dataIndex: "last_login_at",
      width: 180,
      render: (v: number | null | undefined) =>
        v ? new Date(v * 1000).toLocaleString() : "—",
    },
    {
      title: "操作",
      width: 280,
      render: (_: unknown, row: RbacUserRow) => (
        <Space wrap size={[4, 4]}>
          {(catalogQuery.data || []).map((r) => (
            <Button
              key={r.code}
              size="small"
              type={row.role === r.code ? "primary" : "default"}
              onClick={() => assignMut.mutate({ phone: row.phone, role: r.code })}
            >
              {r.label}
            </Button>
          ))}
          {row.role_locked ? (
            <Button
              size="small"
              danger
              onClick={() => assignMut.mutate({ phone: row.phone, role: undefined })}
            >
              解锁
            </Button>
          ) : null}
        </Space>
      ),
    },
  ];

  const [coachTab, setCoachTab] = useCoachView("/settings", "user");

  const tabItems = [
    {
      key: "user",
      label: "用户偏好",
      children: (
        <Card className="!rounded-xl !border-[#e8eef7] shadow-sm">
          <Alert
            type="info"
            showIcon
            className="!mb-4"
            message="保存后立即生效：主题、侧边栏、默认首页、看板刷新间隔等"
          />
          <Form
            form={form}
            layout="vertical"
            onFinish={(values) => saveMut.mutate(values)}
            disabled={userQuery.isLoading}
          >
            <Row gutter={24}>
              <Col xs={24} md={12}>
                <Form.Item name="theme" label="主题">
                  <Select
                    options={[
                      { label: "浅色", value: "light" },
                      { label: "深色", value: "dark" },
                    ]}
                  />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item name="locale" label="语言">
                  <Select
                    options={[
                      { label: "简体中文", value: "zh-CN" },
                      { label: "English", value: "en-US" },
                    ]}
                  />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item name="default_module" label="登录后默认页面">
                  <Select options={moduleOptions} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item name="dashboard_refresh_seconds" label="看板自动刷新（秒）">
                  <Select options={[30, 60, 120, 300].map((v) => ({ label: `${v} 秒`, value: v }))} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item name="email_notifications" label="邮件通知" valuePropName="checked">
                  <Switch />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item name="compact_sidebar" label="紧凑侧边栏" valuePropName="checked">
                  <Switch />
                </Form.Item>
              </Col>
            </Row>
            <Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={saveMut.isPending}>
              保存偏好
            </Button>
          </Form>
        </Card>
      ),
    },
    ...(canManageRoles
      ? [
          {
            key: "roles",
            label: "角色管理",
            children: (
              <Card className="!rounded-xl !border-[#e8eef7] shadow-sm">
                <Alert
                  type="info"
                  showIcon
                  className="!mb-4"
                  message="为手机号锁定角色后，登录将强制使用该身份（忽略自选）。解锁即可恢复自选。"
                />
                <Form data-coach="settings-assign"
                  form={assignForm}
                  layout="inline"
                  className="!mb-4"
                  onFinish={(v) => assignMut.mutate(v)}
                >
                  <Form.Item
                    name="phone"
                    rules={[
                      { required: true, message: "填写手机号" },
                      { pattern: /^1[3-9]\d{9}$/, message: "11 位手机号" },
                    ]}
                  >
                    <Input placeholder="手机号" style={{ width: 160 }} />
                  </Form.Item>
                  <Form.Item name="role" rules={[{ required: true, message: "选择角色" }]}>
                    <Select
                      placeholder="角色"
                      style={{ width: 160 }}
                      options={(catalogQuery.data || []).map((r) => ({
                        value: r.code,
                        label: r.label,
                      }))}
                    />
                  </Form.Item>
                  <Form.Item>
                    <Button
                      type="primary"
                      htmlType="submit"
                      icon={<UserSwitchOutlined />}
                      loading={assignMut.isPending}
                    >
                      分配并锁定
                    </Button>
                  </Form.Item>
                </Form>
                <Table data-coach="settings-users"
                  rowKey="phone"
                  size="small"
                  loading={rolesQuery.isLoading}
                  columns={roleColumns}
                  dataSource={rolesQuery.data || []}
                  pagination={{ pageSize: 8 }}
                  locale={{ emptyText: "暂无登录记录。用户登录后会出现在此列表。" }}
                />
              </Card>
            ),
          },
          {
            key: "departments",
            label: "部门成员",
            children: (
              <Card className="!rounded-xl !border-[#e8eef7] shadow-sm">
                <Alert
                  type="info"
                  showIcon
                  className="!mb-4"
                  message="一人一部门：按手机号挂入部门。勾选「部门经理」并保存后，会自动锁定为部门经理（不覆盖已锁定的 HR/财务/管理员）；取消勾选或移出时，仅自动解锁「由部门联动产生」的部门经理锁定，角色管理里手动锁的部门经理不会被清掉。"
                />
                <Form
                  form={deptForm}
                  layout="inline"
                  className="!mb-4"
                  onFinish={(v) => createDeptMut.mutate(v)}
                >
                  <Form.Item name="name" rules={[{ required: true, message: "部门名称" }]}>
                    <Input placeholder="部门名称" style={{ width: 160 }} />
                  </Form.Item>
                  <Form.Item
                    name="code"
                    rules={[
                      { required: true, message: "编码" },
                      { pattern: /^[a-zA-Z0-9_-]{2,64}$/, message: "字母数字_-" },
                    ]}
                  >
                    <Input placeholder="编码 code" style={{ width: 140 }} />
                  </Form.Item>
                  <Form.Item>
                    <Button type="primary" htmlType="submit" loading={createDeptMut.isPending}>
                      新建部门
                    </Button>
                  </Form.Item>
                </Form>

                {(deptsQuery.data || []).length === 0 ? (
                  <Empty description="暂无部门，请先新建" />
                ) : (
                  <Space direction="vertical" size={16} style={{ width: "100%" }}>
                    <Select
                      style={{ width: 280 }}
                      value={selectedDeptId || undefined}
                      options={(deptsQuery.data || []).map((d: OrgDepartment) => ({
                        value: d.id,
                        label: `${d.name}（${d.code}）`,
                      }))}
                      onChange={(id) => {
                        setSelectedDeptId(id);
                        setDraftMembers([]);
                      }}
                    />
                    <Form
                      form={memberForm}
                      layout="inline"
                      onFinish={(v) => {
                        const phone = String(v.phone || "").trim();
                        if (draftMembers.some((m) => m.phone === phone)) {
                          message.warning("该手机号已在列表中");
                          return;
                        }
                        setDraftMembers((prev) => [
                          ...prev,
                          {
                            id: `draft-${phone}`,
                            department_id: selectedDeptId || "",
                            phone,
                            phone_tail: phone.slice(-4),
                            owner_id: "",
                            is_manager: !!v.is_manager,
                          },
                        ]);
                        memberForm.resetFields();
                      }}
                    >
                      <Form.Item
                        name="phone"
                        rules={[
                          { required: true, message: "手机号" },
                          { pattern: /^1[3-9]\d{9}$/, message: "11 位手机号" },
                        ]}
                      >
                        <Input placeholder="成员手机号" style={{ width: 160 }} />
                      </Form.Item>
                      <Form.Item name="is_manager" valuePropName="checked" initialValue={false}>
                        <Checkbox>部门经理/产品经理</Checkbox>
                      </Form.Item>
                      <Form.Item>
                        <Button htmlType="submit">加入列表</Button>
                      </Form.Item>
                    </Form>
                    <Table
                      rowKey={(r) => r.phone || r.id}
                      size="small"
                      loading={membersQuery.isLoading}
                      dataSource={draftMembers}
                      pagination={false}
                      columns={[
                        { title: "手机号", dataIndex: "phone", width: 140 },
                        {
                          title: "部门经理",
                          dataIndex: "is_manager",
                          width: 100,
                          render: (v: boolean, row: OrgMember) => (
                            <Checkbox
                              checked={!!v}
                              onChange={(e) =>
                                setDraftMembers((prev) =>
                                  prev.map((m) =>
                                    m.phone === row.phone
                                      ? { ...m, is_manager: e.target.checked }
                                      : m
                                  )
                                )
                              }
                            />
                          ),
                        },
                        {
                          title: "操作",
                          width: 80,
                          render: (_: unknown, row: OrgMember) => (
                            <Button
                              size="small"
                              danger
                              onClick={() =>
                                setDraftMembers((prev) => prev.filter((m) => m.phone !== row.phone))
                              }
                            >
                              移除
                            </Button>
                          ),
                        },
                      ]}
                    />
                    <Button
                      type="primary"
                      icon={<SaveOutlined />}
                      disabled={!selectedDeptId}
                      loading={saveMembersMut.isPending}
                      onClick={() => saveMembersMut.mutate()}
                    >
                      保存本部门成员
                    </Button>
                  </Space>
                )}
              </Card>
            ),
          },
        ]
      : []),
    {
      key: "features",
      label: "功能开关",
      children: (
        <Card className="!rounded-xl !border-[#e8eef7] shadow-sm">
          <Alert
            type="warning"
            showIcon
            className="!mb-4"
            message="以下开关可运行时切换，无需重启后端（重启后仍保留覆盖值）"
          />
          <Form form={featureForm} layout="vertical" onFinish={(values) => featureMut.mutate(values)}>
            <Form.Item name="browser_use_playwright" label="Playwright 浏览器抓取" valuePropName="checked">
              <Switch checkedChildren="开" unCheckedChildren="关" />
            </Form.Item>
            <Form.Item name="auth_demo_echo_code" label="登录验证码演示回显" valuePropName="checked">
              <Switch checkedChildren="开" unCheckedChildren="关" />
            </Form.Item>
            <Form.Item label="SMTP 邮件">
              <Typography.Text type={sys?.features.smtp_configured ? "success" : "secondary"}>
                {sys?.features.smtp_configured ? "已配置（需在 .env 修改）" : "未配置"}
              </Typography.Text>
            </Form.Item>
            <Form.Item label="阿里云短信（真实验证码）">
              <Typography.Text type={sys?.features.sms_configured ? "success" : "warning"}>
                {sys?.features.sms_configured
                  ? "已配置：注册验证码将发送到真实手机号"
                  : "未配置：当前为开发演示回显模式，请在 .env 配置阿里云短信凭据"}
              </Typography.Text>
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={featureMut.isPending}>
              应用开关
            </Button>
          </Form>
        </Card>
      ),
    },
    {
      key: "llm",
      label: "AI 配置",
      children: (
        <Card loading={systemQuery.isLoading} className="!rounded-xl !border-[#e8eef7] shadow-sm">
          <Descriptions column={1} bordered size="small">
            <Descriptions.Item label="提供商">{sys?.llm.provider}</Descriptions.Item>
            <Descriptions.Item label="模型">{sys?.llm.model}</Descriptions.Item>
            <Descriptions.Item label="API 地址">{sys?.llm.base_url}</Descriptions.Item>
            <Descriptions.Item label="API Key">
              {sys?.llm.api_key_configured ? sys.llm.api_key_hint : "未配置"}
            </Descriptions.Item>
            <Descriptions.Item label="Embedding">{sys?.llm.embedding_model}</Descriptions.Item>
            <Descriptions.Item label="上下文上限">
              {sys?.llm.max_context_chars?.toLocaleString()} 字符
            </Descriptions.Item>
          </Descriptions>
        </Card>
      ),
    },
    {
      key: "storage",
      label: "存储与基础设施",
      children: (
        <Card loading={systemQuery.isLoading} className="!rounded-xl !border-[#e8eef7] shadow-sm">
          <Descriptions column={1} bordered size="small">
            <Descriptions.Item label="数据库">
              {sys?.storage.database_configured ? "已配置" : "未配置"}
            </Descriptions.Item>
            <Descriptions.Item label="Redis">
              {sys?.storage.redis_configured ? "已配置" : "未配置"}
            </Descriptions.Item>
            <Descriptions.Item label="MinIO 端点">{sys?.storage.minio_endpoint}</Descriptions.Item>
            <Descriptions.Item label="存储桶">{sys?.storage.minio_bucket}</Descriptions.Item>
            <Descriptions.Item label="MinIO 凭据">
              {sys?.storage.minio_configured ? "已配置" : "未配置"}
            </Descriptions.Item>
            <Descriptions.Item label="WebRTC TURN">
              默认 turn:127.0.0.1:3478（docker compose up -d coturn）
            </Descriptions.Item>
          </Descriptions>
        </Card>
      ),
    },
  ];

  return (
    <PageShell>
      <PageHeader
        title="系统设置"
        subtitle="用户偏好即时生效；系统凭据需在 .env 配置后重载"
        extra={
          <Button icon={<ReloadOutlined />} loading={reloadMut.isPending} onClick={() => reloadMut.mutate()}>
            重载配置
          </Button>
        }
      />

      <PageBody className="settings-body">
        <div className="flex-1 min-h-0 rounded-xl border border-slate-200 bg-white px-4 py-3 overflow-auto">
          <Tabs activeKey={coachTab} onChange={setCoachTab} items={tabItems} />
        </div>
      </PageBody>
    </PageShell>
  );
}
