import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageBody, PageHeader, PageShell } from "../../components/Layout/PageShell";
import {
  App as AntdApp,
  Avatar,
  Button,
  Card,
  Col,
  Descriptions,
  Form,
  Input,
  Modal,
  Row,
  Select,
  Space,
  Switch,
  Tag,
  Typography
} from "antd";
import { EditOutlined, SaveOutlined, UserOutlined } from "@ant-design/icons";
import { Link } from "react-router-dom";
import { fetchUserSettings, type UserSettings } from "../../services/settings";
import {
  fetchMyProfile,
  updateMyProfile,
  type MyProfilePatch
} from "../../services/auth";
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
  const updateUser = useAuthStore((s) => s.updateUser);
  const applyPrefs = useUserPrefsStore((s) => s.apply);
  const canOpenSystemSettings = hasPermission(user?.permissions, "system:settings");
  const [form] = Form.useForm<UserSettings>();
  const [editOpen, setEditOpen] = useState(false);
  const [editForm] = Form.useForm<MyProfilePatch>();

  const userQuery = useQuery({
    queryKey: ["settings-user"],
    queryFn: fetchUserSettings
  });

  const profileQuery = useQuery({
    queryKey: ["auth-profile"],
    queryFn: fetchMyProfile
  });

  const profile = profileQuery.data;
  const displayName = profile?.display_name || user?.name || "—";
  const contactPhone = profile?.contact_phone || user?.phone || "—";
  const email = profile?.email || user?.email || "—";

  const PHONE_PATTERN = /^1[3-9]\d{9}$/;
  const openEditModal = () => setEditOpen(true);

  // 打开弹窗时回填当前资料；非手机号的历史值不预填，避免校验直接报错
  useEffect(() => {
    if (!editOpen) return;
    const phoneCandidate = profile?.contact_phone || user?.phone || "";
    editForm.setFieldsValue({
      display_name: profile?.display_name || user?.name || "",
      email: profile?.email || user?.email || "",
      contact_phone: PHONE_PATTERN.test(phoneCandidate) ? phoneCandidate : ""
    });
  }, [editOpen, profile, user, editForm]);

  const profileMut = useMutation({
    mutationFn: (values: MyProfilePatch) => updateMyProfile(values),
    onSuccess: (data) => {
      message.success("个人信息已更新");
      updateUser({
        name: data.display_name,
        phone: data.contact_phone || data.account_phone || user?.phone || "",
        email: data.email
      });
      queryClient.setQueryData(["auth-profile"], data);
      queryClient.invalidateQueries({ queryKey: ["auth-profile"] });
      setEditOpen(false);
    },
    onError: (error) => {
      const detail = (error as { response?: { data?: { detail?: string } } })?.response?.data
        ?.detail;
      message.error(detail || (error as Error)?.message || "个人信息保存失败");
    }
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
    <PageShell>
      <PageHeader title="个人中心" subtitle="账号信息与个人偏好" />

      <PageBody>
      <Card
        size="small"
        title="账号信息"
        className="flex-1"
        extra={
          <Button
            size="small"
            icon={<EditOutlined />}
            onClick={openEditModal}
            loading={profileQuery.isLoading}
          >
            编辑个人信息
          </Button>
        }
      >
        <div className="flex flex-wrap items-center gap-4 mb-4">
          <Avatar size={64} icon={<UserOutlined />} className="!bg-[#2457E6]" />
          <div>
            <div className="text-lg font-semibold text-slate-800">{displayName}</div>
            <div className="text-sm text-slate-500 mt-1">
              {user?.roleLabel ? <Tag color="blue">{user.roleLabel}</Tag> : null}
              <span className="ml-1">{contactPhone}</span>
            </div>
          </div>
        </div>
        <Descriptions size="small" column={{ xs: 1, sm: 2 }}>
          <Descriptions.Item label="显示名">{displayName}</Descriptions.Item>
          <Descriptions.Item label="手机号">{contactPhone}</Descriptions.Item>
          <Descriptions.Item label="邮箱">{email}</Descriptions.Item>
          <Descriptions.Item label="角色">
            {profile?.role_label || user?.roleLabel || user?.role || "—"}
          </Descriptions.Item>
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

      <Modal
        title="编辑个人信息"
        open={editOpen}
        onCancel={() => setEditOpen(false)}
        onOk={() => editForm.submit()}
        okText="保存"
        cancelText="取消"
        confirmLoading={profileMut.isPending}
        destroyOnClose
        maskClosable={!profileMut.isPending}
      >
        <Form
          form={editForm}
          layout="vertical"
          preserve={false}
          onFinish={(values) => profileMut.mutate(values)}
        >
          <Form.Item
            name="display_name"
            label="显示名"
            rules={[
              { required: true, whitespace: true, message: "请输入显示名" },
              { max: 32, message: "显示名最多 32 个字符" }
            ]}
          >
            <Input placeholder="请输入显示名" maxLength={32} allowClear />
          </Form.Item>
          <Form.Item
            name="email"
            label="邮箱"
            rules={[{ type: "email", message: "邮箱格式不正确" }]}
          >
            <Input placeholder="请输入邮箱（可留空）" maxLength={64} allowClear />
          </Form.Item>
          <Form.Item
            name="contact_phone"
            label="联系电话"
            rules={[
              {
                pattern: /^1[3-9]\d{9}$/,
                message: "请输入 11 位中国大陆手机号"
              }
            ]}
          >
            <Input placeholder="请输入联系电话（可留空）" maxLength={11} allowClear />
          </Form.Item>
          <Typography.Text type="secondary" className="text-xs">
            角色与权限由管理员在系统设置中统一分配，不支持在此修改。
          </Typography.Text>
        </Form>
      </Modal>
      </PageBody>
    </PageShell>
  );
}
