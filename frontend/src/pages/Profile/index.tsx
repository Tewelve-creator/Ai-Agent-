import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  App as AntdApp,
  Avatar,
  Button,
  Card,
  Col,
  Descriptions,
  Form,
  Row,
  Select,
  Space,
  Switch,
  Tag,
  Typography
} from "antd";
import { SaveOutlined, UserOutlined } from "@ant-design/icons";
import { Link } from "react-router-dom";
import { fetchUserSettings, type UserSettings } from "../../services/settings";
import { useAuthStore } from "../../stores/auth";
import { useUserPrefsStore } from "../../stores/userPrefs";
import { hasPermission } from "../../constants/roles";

const { Title, Text } = Typography;

const moduleOptions = [
  { label: "首页", value: "/home" },
  { label: "办公助手", value: "/assistant" },
  { label: "考勤中心", value: "/attendance" },
  { label: "日程", value: "/calendar" },
  { label: "邮件", value: "/email" },
  { label: "OA 审批", value: "/oa" },
  { label: "知识库 RAG", value: "/rag" },
  { label: "工作流", value: "/workflow" },
  { label: "数据分析", value: "/data" }
];

export default function ProfilePage() {
  const { message } = AntdApp.useApp();
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const loggedAt = useAuthStore((s) => s.loggedAt);
  const applyPrefs = useUserPrefsStore((s) => s.apply);
  const canOpenSystemSettings = hasPermission(user?.permissions, "system:settings");
  const [form] = Form.useForm<UserSettings>();

  const userQuery = useQuery({
    queryKey: ["settings-user"],
    queryFn: fetchUserSettings
  });

  useEffect(() => {
    if (userQuery.data) form.setFieldsValue(userQuery.data);
  }, [userQuery.data, form]);

  const saveMut = useMutation({
    mutationFn: (values: UserSettings) => applyPrefs(values),
    onSuccess: () => {
      message.success("偏好已保存");
      queryClient.invalidateQueries({ queryKey: ["settings-user"] });
    },
    onError: () => message.error("保存失败")
  });

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <div>
        <Title level={3} style={{ marginBottom: 4 }}>
          个人中心
        </Title>
        <Text type="secondary">账号信息与个人偏好</Text>
      </div>

      <Card size="small" title="账号信息">
        <div className="flex flex-wrap items-center gap-4 mb-4">
          <Avatar size={64} icon={<UserOutlined />} className="!bg-[#2457E6]" />
          <div>
            <div className="text-lg font-semibold text-slate-800">{user?.name || "用户"}</div>
            <div className="text-sm text-slate-500 mt-1">
              {user?.roleLabel ? <Tag color="blue">{user.roleLabel}</Tag> : null}
              <span className="ml-1">{user?.phone || "—"}</span>
            </div>
          </div>
        </div>
        <Descriptions size="small" column={{ xs: 1, sm: 2 }}>
          <Descriptions.Item label="显示名">{user?.name || "—"}</Descriptions.Item>
          <Descriptions.Item label="手机号">{user?.phone || "—"}</Descriptions.Item>
          <Descriptions.Item label="角色">{user?.roleLabel || user?.role || "—"}</Descriptions.Item>
          <Descriptions.Item label="登录时间">
            {loggedAt ? new Date(loggedAt).toLocaleString("zh-CN") : "—"}
          </Descriptions.Item>
          <Descriptions.Item label="权限点数" span={2}>
            {user?.permissions?.includes("*")
              ? "全部（管理员）"
              : `${user?.permissions?.length ?? 0} 项`}
          </Descriptions.Item>
        </Descriptions>
        {canOpenSystemSettings ? (
          <div className="mt-3">
            <Link to="/settings" className="text-[#246BFE]">
              前往系统设置（管理员）→
            </Link>
          </div>
        ) : null}
      </Card>

      <Card size="small" title="个人偏好">
        <Form
          form={form}
          layout="vertical"
          onFinish={(values) => saveMut.mutate(values)}
          disabled={userQuery.isLoading}
        >
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item name="theme" label="主题">
                <Select
                  options={[
                    { label: "浅色", value: "light" },
                    { label: "深色", value: "dark" }
                  ]}
                />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item name="locale" label="语言">
                <Select
                  options={[
                    { label: "简体中文", value: "zh-CN" },
                    { label: "English", value: "en-US" }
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
                <Select
                  options={[30, 60, 120, 300].map((v) => ({
                    label: `${v} 秒`,
                    value: v
                  }))}
                />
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
    </Space>
  );
}
