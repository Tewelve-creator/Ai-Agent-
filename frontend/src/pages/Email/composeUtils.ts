import type { EmailDetail } from "../../types/email";

export type ComposeMode = "reply" | "replyAll" | "forward";

export function formatAccountSender(email: string, name?: string) {
  const display = (name || email.split("@")[0] || "用户").trim();
  return `${display} <${email}>`;
}

export function parseSender(sender: string) {
  const m = sender.match(/^(.*?)\s*<([^>]+)>$/);
  if (m) return { name: m[1].trim() || m[2].trim(), email: m[2].trim() };
  return { name: sender, email: sender };
}

export function splitAddresses(raw: string) {
  return raw
    .split(/[;,]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function addressEmail(part: string) {
  return parseSender(part).email.toLowerCase();
}

function uniqueAddresses(list: string[]) {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const item of list) {
    const key = addressEmail(item);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    result.push(item);
  }
  return result;
}

function withPrefix(subject: string, prefix: "Re:" | "Fw:") {
  const trimmed = subject.trim();
  if (trimmed.toLowerCase().startsWith(prefix.toLowerCase())) return trimmed;
  return `${prefix} ${trimmed}`;
}

export function buildComposeDraft(detail: EmailDetail, mode: ComposeMode, selfEmail: string) {
  const self = selfEmail.trim().toLowerCase();
  const others = splitAddresses(detail.recipients).filter((item) => addressEmail(item) !== self);

  /** 收件人只展示姓名/部门，不带 <邮箱> */
  const displayOnly = (raw: string) => {
    const { name, email } = parseSender(raw);
    if (name && name !== email) return name;
    return email;
  };

  if (mode === "forward") {
    return {
      title: "转发邮件",
      to: "",
      subject: withPrefix(detail.subject, "Fw:"),
      body: ""
    };
  }

  const to =
    mode === "replyAll"
      ? uniqueAddresses([detail.sender, ...others]).map(displayOnly).join("; ")
      : displayOnly(detail.sender);

  return {
    title: mode === "replyAll" ? "全部回复" : "回复邮件",
    to,
    subject: withPrefix(detail.subject, "Re:"),
    body: ""
  };
}
