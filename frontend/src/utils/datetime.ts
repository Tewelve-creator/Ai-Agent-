import dayjs, { type Dayjs } from "dayjs";

/** 本地墙钟时间，避免 toISOString() 转成 UTC 后被后端去掉时区再被前端当成本地凌晨 */
export function toLocalISO(d: Dayjs | Date | string) {
  return dayjs(d).format("YYYY-MM-DDTHH:mm:ss");
}

export function parseEventTime(iso: string) {
  // 无时区按本地解析；有 Z / 偏移则按绝对时间
  return dayjs(iso);
}
