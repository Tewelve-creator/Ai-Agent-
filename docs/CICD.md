# GitHub Actions 自动部署

目标仓库：[Tewelve-creator/Ai-Agent-](https://github.com/Tewelve-creator/Ai-Agent-)
生产地址：http://23.141.172.178

推送 main 后，GitHub Actions 会检查前端类型并生成生产文件，测试生产访问控制，使用临时 PostgreSQL + pgvector 验证全新数据库迁移，全部通过后发布到服务器。Pull Request 只运行检查，不访问服务器。

## 一次性配置

1. 在 GitHub 仓库 Settings → Secrets and variables → Actions 创建：
   - Secret SSH_PRIVATE_KEY：专门用于 CI 的 Ed25519 私钥全文。
   - Secret SSH_KNOWN_HOSTS：已核实的服务器 SSH 主机公钥行。
   - Variable DEPLOY_HOST：23.141.172.178。
   - Variable DEPLOY_ENABLED：首次准备时设为 false，服务器接收器安装完成后再设为 true。未启用时仅运行构建测试。
   私钥只存 GitHub Secrets，不提交到仓库，不粘贴到聊天。
2. 在服务器 root 终端，从已核实的本仓库副本执行：
   ```bash
   CI_SSH_PUBLIC_KEY='ssh-ed25519 替换为CI公钥' bash scripts/deploy/bootstrap-ci.sh
   ```
   该脚本只安装部署接收器并保留旧版本为回滚目标。CI 公钥受到 forced command 限制，不能用作交互式 SSH、端口转发或文件传输。
3. 确认 SSH Secrets 已保存、服务器接收器已安装，将 DEPLOY_ENABLED 设为 true，再在 Actions 页面运行 Build and deploy AI Agent，或推送 main。

CI 持续使用的密钥与聊天中一次性部署授权是两把不同的密钥。一次性授权可在配置完成后移除；CI 公钥必须保留，之后的自动部署才可运行。

## 发布行为

- 运行目录：/opt/ai-agent/current，版本位于 /opt/ai-agent/releases。
- 环境配置仍由 /opt/ai-agent/.env 管理。
- 账号、上传和生成文件链接到现有 backend/storage、backend/generated，发布包不包含这些数据。
- 依赖没变化时复用现有虚拟环境；发生变化时为新版本建立独立环境。
- 更新前短暂停止后端，备份 PostgreSQL、账号和配置，再执行 Alembic 迁移。
- 更新后检查 ready；不通过则切回旧后端版本并重启。
- 数据库迁移不自动逆向执行。迁移必须向后兼容；不兼容时应在维护窗口按备份恢复。
- 前端在后端通过检查后原子切换到新版本。
- Nginx、数据库、Redis、MinIO 保留现有配置与数据。
- 生产环境不自动创建固定密码演示账号，旧用户名管理员注册、匿名和演示入口保持关闭。
- 当前仍使用 HTTP/IP；HTTPS 和 TURN 没有在此流水线中新增。

## 查看和维护

GitHub Actions 页面可查看构建和部署日志。服务器检查：

```bash
systemctl status ai-agent-backend --no-pager
journalctl -u ai-agent-backend -n 100 --no-pager
cat /opt/ai-agent-deploy/deployed-commit
curl -fsS http://127.0.0.1:8000/api/v1/health
```

备份目录 /var/backups/ai-agent/ci-时间-提交号 含密钥和业务数据，仅 root 可读。
旧版本和备份默认保留，需定期按磁盘空间和保留策略清理。
首次安装依赖耗时较长；不要在 GitHub 运行中重复点击发布。

## 日常更新

在自己电脑的 PowerShell 进入原项目目录，修改代码后提交并推送：

```powershell
cd "E:/Users/i/Desktop/项目汇总/ai-agent"
git status
git add -A
git commit -m "说明本次更新"
git push origin main
```

推送后在仓库 Actions 页面查看构建和部署结果。构建失败不会执行部署，部署健康检查失败会尝试切回上一个应用版本。
不需要每次生成 SSH 密钥；长期 CI 密钥保存在 GitHub Secrets，服务器只保留受限公钥。
服务器环境参数仍在 /opt/ai-agent/.env；修改本地 .env 不会自动上传或改变生产配置。
原有用户名账号仍可在登录页使用；手机号账号也继续使用原手机号和密码。

## 公网短信注册

生产环境首次安装短信配置接收器后，在 GitHub 的 production 环境中保存 SMS_SETTINGS_JSON Secret，然后手动运行 Configure production SMS 工作流。
JSON 必须包含 ALIYUN_ACCESS_KEY_ID、ALIYUN_ACCESS_KEY_SECRET、ALIYUN_SMS_SIGN_NAME、ALIYUN_SMS_TEMPLATE_CODE；可选参数为 ALIYUN_SMS_TEMPLATE_PARAM、ALIYUN_SMS_SCHEME_NAME、ALIYUN_SMS_ENDPOINT。
该工作流通过现有受限 SSH 密钥，只更新允许的短信字段，并强制关闭 AUTH_DEMO_ECHO_CODE。其他生产配置保持不变，更新前备份，重启检查失败则恢复原配置。
短信配置不放入代码、构建产物或公开日志。日常代码发布继续保留服务器 .env，短信参数变更时再单独运行配置工作流。
生产短信验证码不会回显到网页。默认限制每 IP 每分钟 6 次、每手机号每小时 5 次、全站每小时 100 次；成功发送后同一号码还需等待 60 秒才能重发。
