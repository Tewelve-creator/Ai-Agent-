import { useEffect, useRef, useState } from "react";
import { Button, Form, Input, message } from "antd";
import {
  MobileOutlined,
  LockOutlined,
  SafetyCertificateOutlined,
  UserOutlined
} from "@ant-design/icons";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { registerByPhone, sendLoginCode } from "../../services/auth";
import { useAuthStore, isValidAuthToken, setAuthRememberMode } from "../../stores/auth";
import { useAssistantStore } from "../../stores/assistant";
import { clearOwnerAuth, setOwnerAuth } from "../../utils/ownerId";
import { defaultHomeForRole, type RoleCode } from "../../constants/roles";
import "./register.css";

type RegisterForm = {
  username: string;
  phone: string;
  code: string;
  password: string;
  confirm: string;
};

function stringifyApiDetail(detail: unknown): string | null {
  if (detail == null || detail === "") return null;
  if (typeof detail === "string") {
    return detail === "Validation failed" ? null : detail;
  }
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object") {
          const row = item as { msg?: unknown; message?: unknown };
          const msg = row.msg ?? row.message;
          return typeof msg === "string" ? msg : null;
        }
        return null;
      })
      .filter((s): s is string => Boolean(s));
    return parts.length ? parts.join("；") : null;
  }
  if (typeof detail === "object") {
    const row = detail as { msg?: unknown; message?: unknown; detail?: unknown };
    if (typeof row.msg === "string") return row.msg;
    if (typeof row.message === "string") return row.message;
    if (typeof row.detail === "string") return row.detail;
  }
  return null;
}

function formatAuthError(err: unknown, fallback: string): string {
  const ax = err as {
    response?: { data?: { detail?: unknown; message?: unknown } };
    message?: string;
    code?: string;
  };
  const fromDetail = stringifyApiDetail(ax.response?.data?.detail);
  if (fromDetail) return fromDetail;
  const fromMessage = stringifyApiDetail(ax.response?.data?.message);
  if (fromMessage) return fromMessage;
  if (ax.message === "Network Error" || ax.code === "ERR_NETWORK") {
    return "无法连接后端服务，请确认后端已启动";
  }
  return fallback;
}

export default function RegisterPage() {
  const navigate = useNavigate();
  const { login, isAuthenticated, token, logout } = useAuthStore();
  const [form] = Form.useForm<RegisterForm>();
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [tip, setTip] = useState("");
  const timerRef = useRef<number | null>(null);
  const [imgBroken, setImgBroken] = useState(false);

  useEffect(() => {
    if (token && !isValidAuthToken(token)) {
      clearOwnerAuth();
      logout();
    }
  }, [token, logout]);

  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
    };
  }, []);

  if (isAuthenticated()) {
    return <Navigate to={defaultHomeForRole(useAuthStore.getState().user?.role)} replace />;
  }

  const startCountdown = (seconds: number) => {
    setCountdown(seconds);
    if (timerRef.current) window.clearInterval(timerRef.current);
    timerRef.current = window.setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          if (timerRef.current) window.clearInterval(timerRef.current);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
  };

  const onSendCode = async () => {
    let phone = "";
    try {
      phone = (await form.validateFields(["phone"])).phone as string;
    } catch {
      message.warning("请先输入正确的手机号");
      return;
    }
    setSending(true);
    setTip("");
    try {
      const result = await sendLoginCode(phone);
      setTip(result.tip || "验证码已发送，请查收短信");
      if (result.demo_code) {
        // 开发演示模式：未配置短信通道时回显验证码，便于本地联调
        form.setFieldsValue({ code: result.demo_code });
        message.info(`演示验证码：${result.demo_code}`);
      } else {
        message.success("验证码已发送到您的手机");
      }
      startCountdown(result.cooldown_seconds || 60);
    } catch (err: unknown) {
      message.error(formatAuthError(err, "验证码发送失败，请稍后重试"));
    } finally {
      setSending(false);
    }
  };

  const onFinish = async (values: RegisterForm) => {
    const phone = (values.phone || "").trim();
    const username = (values.username || "").trim();
    setLoading(true);
    try {
      const res = await registerByPhone(
        phone,
        (values.code || "").trim(),
        values.password,
        username
      );
      const finalRole = (res.role || "employee") as RoleCode;
      try {
        useAssistantStore.getState().resetSession();
      } catch {
        /* ignore */
      }
      setOwnerAuth(res.owner_id, res.ticket, res.expires_at * 1000);
      login({
        phone: res.phone || phone,
        name: res.name || username || `用户${phone.slice(-4)}`,
        token: res.token,
        role: finalRole,
        roleLabel: res.role_label,
        permissions: res.permissions
      });
      message.success("注册成功，已自动登录");
      navigate(defaultHomeForRole(finalRole), { replace: true });
    } catch (err: unknown) {
      message.error(formatAuthError(err, "注册失败，请检查验证码或稍后重试"));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="ao-login-page">
      <div className="ao-login-map" aria-hidden />

      <div className="ao-login-shell">
        <div className="ao-login-card">
          <aside className="ao-login-art" aria-hidden>
            <div className="ao-login-desktop">
              {imgBroken ? (
                <div className="ao-login-desktop-fallback">AI Office</div>
              ) : (
                <img
                  className="ao-login-desktop-img"
                  src="/images/login-office-desktop.png"
                  alt="AI 智能办公桌面场景"
                  onError={() => setImgBroken(true)}
                />
              )}
            </div>
          </aside>

          <section className="ao-login-form-pane">
            <h1 className="ao-login-title">注册账号</h1>

            <Form<RegisterForm>
              form={form}
              className="ao-login-form"
              layout="vertical"
              size="large"
              requiredMark={false}
              autoComplete="on"
              onFinish={onFinish}
              initialValues={{ username: "", phone: "", code: "", password: "", confirm: "" }}
            >
              <Form.Item
                name="username"
                rules={[
                  { required: true, message: "请输入用户名" },
                  { min: 2, max: 20, message: "用户名长度须为 2~20 个字符" }
                ]}
              >
                <Input
                  className="ao-login-input"
                  prefix={<UserOutlined className="text-slate-400" />}
                  placeholder="用户名"
                  autoComplete="username"
                  maxLength={20}
                />
              </Form.Item>

              <Form.Item
                name="phone"
                rules={[
                  { required: true, message: "请输入手机号" },
                  { pattern: /^1[3-9]\d{9}$/, message: "请输入 11 位有效手机号" }
                ]}
              >
                <Input
                  className="ao-login-input"
                  prefix={<MobileOutlined className="text-slate-400" />}
                  placeholder="手机号"
                  autoComplete="tel"
                  inputMode="numeric"
                  maxLength={11}
                />
              </Form.Item>

              <Form.Item
                name="code"
                rules={[
                  { required: true, message: "请输入短信验证码" },
                  { pattern: /^\d{4,8}$/, message: "验证码为 4~8 位数字" }
                ]}
              >
                <Input
                  className="ao-login-input"
                  prefix={<SafetyCertificateOutlined className="text-slate-400" />}
                  placeholder="短信验证码"
                  inputMode="numeric"
                  maxLength={8}
                  suffix={
                    <Button
                      type="link"
                      className="ao-login-code-link"
                      loading={sending}
                      disabled={countdown > 0}
                      onClick={onSendCode}
                    >
                      {countdown > 0 ? `${countdown}s 后重发` : "获取验证码"}
                    </Button>
                  }
                />
              </Form.Item>

              <Form.Item
                name="password"
                rules={[
                  { required: true, message: "请输入密码" },
                  { min: 8, max: 72, message: "密码长度须为 8~72 个字符" }
                ]}
              >
                <Input.Password
                  className="ao-login-input"
                  prefix={<LockOutlined className="text-slate-400" />}
                  placeholder="密码（至少 8 位）"
                  autoComplete="new-password"
                  maxLength={72}
                />
              </Form.Item>

              <Form.Item
                name="confirm"
                dependencies={["password"]}
                rules={[
                  { required: true, message: "请再次输入密码" },
                  ({ getFieldValue }) => ({
                    validator(_rule, value) {
                      if (!value || getFieldValue("password") === value) {
                        return Promise.resolve();
                      }
                      return Promise.reject(new Error("两次输入的密码不一致"));
                    }
                  })
                ]}
              >
                <Input.Password
                  className="ao-login-input"
                  prefix={<LockOutlined className="text-slate-400" />}
                  placeholder="确认密码"
                  autoComplete="new-password"
                  maxLength={72}
                />
              </Form.Item>

              {tip ? <div className="ao-login-tip">{tip}</div> : null}

              <Form.Item className="ao-login-submit-item">
                <Button
                  type="primary"
                  htmlType="submit"
                  className="ao-login-submit"
                  loading={loading}
                  block
                >
                  注册并登录
                </Button>
              </Form.Item>

              <div className="ao-login-register-link">
                已有账号？
                <Link to="/login">去登录</Link>
              </div>
            </Form>
          </section>
        </div>
      </div>
    </div>
  );
}
