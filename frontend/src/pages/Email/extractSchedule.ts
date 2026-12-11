import dayjs, { type Dayjs } from "dayjs";

/** 从导入信封 / 提取结果解析日期，用于「转为任务」排期。 */

const DATE_RE =
  /(?:(\d{4})[-/年])?\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?|(下周[一二三四五六日天]|本周[一二三四五六日天]|明天|后天)/g;

const WEEKDAY: Record<string, number> = {
  日: 0,
  天: 0,
  一: 1,
  二: 2,
  三: 3,
  四: 4,
  五: 5,
  六: 6
};

function nextWeekday(base: Dayjs, weekday: number, weekOffset: number) {
  const current = base.day();
  let add = (weekday - current + 7) % 7;
  if (weekOffset > 0) add += 7 * weekOffset;
  if (add === 0 && weekOffset === 0) add = 7;
  return base.add(add, "day");
}

export function parseDateMention(raw: string, base = dayjs()): Dayjs | null {
  const text = (raw || "").trim();
  if (!text) return null;

  if (text === "明天") return base.add(1, "day").startOf("day");
  if (text === "后天") return base.add(2, "day").startOf("day");

  const relative = text.match(/^(本周|下周)([一二三四五六日天])$/);
  if (relative) {
    const wd = WEEKDAY[relative[2]];
    if (wd === undefined) return null;
    return nextWeekday(base.startOf("day"), wd, relative[1] === "下周" ? 1 : 0);
  }

  const m = text.match(/(?:(\d{4})[-/年])?\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?/);
  if (!m) return null;
  const year = m[1] ? Number(m[1]) : base.year();
  const month = Number(m[2]);
  const day = Number(m[3]);
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  let d = dayjs(`${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`);
  if (!d.isValid()) return null;
  if (!m[1] && d.isBefore(base.startOf("day").subtract(30, "day"))) {
    d = d.add(1, "year");
  }
  return d.startOf("day");
}

export function collectDateMentions(...chunks: Array<string | string[] | undefined | null>): string[] {
  const found: string[] = [];
  for (const chunk of chunks) {
    if (!chunk) continue;
    const texts = Array.isArray(chunk) ? chunk : [chunk];
    for (const text of texts) {
      DATE_RE.lastIndex = 0;
      let m: RegExpExecArray | null;
      while ((m = DATE_RE.exec(text))) {
        found.push(m[0]);
      }
    }
  }
  return [...new Set(found)];
}

function atHour(day: Dayjs, hour: number, minute = 0) {
  return day.hour(hour).minute(minute).second(0).millisecond(0);
}

function isMeetingLike(text: string) {
  return /会议|评审|同步|例会|演示|meetup|demo|抽查/.test(text);
}

function isDeadlineLike(text: string) {
  return /前|截止|之前|内完成|提交|到期/.test(text);
}

export type TodoSchedulePlan = {
  start: Dayjs;
  end: Dayjs;
  source: "todo_text" | "extract_dates" | "fallback_tomorrow";
  label: string;
};

/**
 * 导入信封排期：
 * 1. 待办自身含日期 → 用该日
 * 2. 会议类待办 → 优先会议日
 * 3. 其余待办 → 优先截止日（如「8月24日前」）
 * 4. 都没有 → 明天（兜底）
 * 不用「收件时间」当日程日。
 */
export function planTodoSchedules(
  todos: string[],
  extractDates: string[] = [],
  corpus: string[] = [],
  limit = 6
): TodoSchedulePlan[] {
  const now = dayjs();
  const selected = todos.slice(0, Math.max(1, limit));
  const joinedCorpus = corpus.join("\n");

  const allRaw = [...extractDates, ...collectDateMentions(...corpus, ...selected)];
  const dated = allRaw
    .map((raw) => {
      const day = parseDateMention(raw, now);
      if (!day || day.isBefore(now.startOf("day"))) return null;
      // 在原文附近看是截止还是会议
      const idx = joinedCorpus.indexOf(raw);
      const around =
        idx >= 0 ? joinedCorpus.slice(Math.max(0, idx - 8), idx + raw.length + 12) : raw;
      return {
        raw,
        day,
        deadline: isDeadlineLike(around) || isDeadlineLike(raw),
        meeting: isMeetingLike(around)
      };
    })
    .filter((x): x is NonNullable<typeof x> => Boolean(x));

  dated.sort((a, b) => a.day.valueOf() - b.day.valueOf());
  const deadlineDay = dated.find((d) => d.deadline)?.day || null;
  const meetingDay = dated.find((d) => d.meeting)?.day || null;
  const anyDay = dated[0]?.day || null;

  const usedOnDay = new Map<string, number>();

  return selected.map((todo) => {
    const fromTodo = collectDateMentions(todo)
      .map((s) => parseDateMention(s, now))
      .find((d): d is Dayjs => d !== null && !d.isBefore(now.startOf("day")));

    let day: Dayjs;
    let source: TodoSchedulePlan["source"];
    if (fromTodo) {
      day = fromTodo;
      source = "todo_text";
    } else if (isMeetingLike(todo) && meetingDay) {
      day = meetingDay;
      source = "extract_dates";
    } else if (deadlineDay || meetingDay || anyDay) {
      day = deadlineDay || anyDay || meetingDay!;
      source = "extract_dates";
    } else {
      day = now.add(1, "day").startOf("day");
      source = "fallback_tomorrow";
    }

    const key = day.format("YYYY-MM-DD");
    const slot = usedOnDay.get(key) || 0;
    usedOnDay.set(key, slot + 1);
    const start = atHour(day, Math.min(10 + slot, 17), 0);
    return {
      start,
      end: start.add(1, "hour"),
      source,
      label: day.format("MM-DD")
    };
  });
}

/** 展示：从信封正文识别到的排期候选日 */
export function listScheduleCandidateLabels(
  extractDates: string[] = [],
  subject = "",
  body = "",
  todos: string[] = []
): string[] {
  const now = dayjs();
  return [...extractDates, ...collectDateMentions(subject, body, ...todos)]
    .map((s) => parseDateMention(s, now))
    .filter((d): d is Dayjs => d !== null && !d.isBefore(now.startOf("day")))
    .sort((a, b) => a.valueOf() - b.valueOf())
    .map((d) => d.format("YYYY-MM-DD"))
    .filter((v, i, arr) => arr.indexOf(v) === i);
}

/** 手动「创建任务」弹窗：优先用正文/主题里最早未过期日期 */
export function guessTaskStart(subject: string, body: string): Dayjs {
  const now = dayjs();
  const mentions = collectDateMentions(subject, body)
    .map((s) => parseDateMention(s, now))
    .filter((d): d is Dayjs => Boolean(d))
    .filter((d) => !d.isBefore(now.startOf("day")))
    .sort((a, b) => a.valueOf() - b.valueOf());

  const time = (body || "").match(/(\d{1,2}):(\d{2})/);
  const hour = time ? Math.min(23, Number(time[1])) : 10;
  const minute = time ? Math.min(59, Number(time[2])) : 0;

  if (mentions[0]) {
    return atHour(mentions[0], hour, minute);
  }

  let start = atHour(now, hour, minute);
  if (start.isBefore(now)) start = start.add(1, "day");
  return start;
}
