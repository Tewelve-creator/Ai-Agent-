import { useEffect, useState } from "react";
import { DatePicker, Input, Modal, Select } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import type { EmailDetail } from "../../../types/email";
import type { EventType } from "../../../types/calendar";
import { parseSender } from "../composeUtils";
import { toLocalISO } from "../../../utils/datetime";
import { guessTaskStart } from "../extractSchedule";

type Props = {
  open: boolean;
  detail?: EmailDetail;
  submitting: boolean;
  onCancel: () => void;
  onSubmit: (payload: {
    title: string;
    description: string;
    start_at: string;
    end_at: string;
    location: string;
    participants: string;
    event_type: EventType;
  }) => void;
};

function extractLocation(body: string) {
  const m = body.match(/(?:地点|会议室)[:：]\s*([^\n]+)/);
  return m?.[1]?.trim().replace(/（.*$/, "").trim() || "";
}

export default function CreateTaskModal({ open, detail, submitting, onCancel, onSubmit }: Props) {
  const [title, setTitle] = useState("");
  const [location, setLocation] = useState("");
  const [participants, setParticipants] = useState("");
  const [description, setDescription] = useState("");
  const [range, setRange] = useState<[Dayjs, Dayjs] | null>(null);
  const [eventType, setEventType] = useState<EventType>("my");

  useEffect(() => {
    if (!open || !detail) return;
    const start = guessTaskStart(detail.subject, detail.body);
    setTitle(detail.subject.replace(/^【.*?】/, "").trim() || detail.subject);
    setLocation(extractLocation(detail.body));
    setParticipants(parseSender(detail.sender).email);
    // 备注只留简短来源，不整段粘贴邮件正文
    setDescription(`来自邮件：${detail.subject}`);
    setRange([start, start.add(1, "hour")]);
    setEventType(/会议|同步|例会/.test(detail.subject + detail.body) ? "team" : "my");
  }, [open, detail]);

  return (
    <Modal
      title="从邮件创建任务"
      open={open}
      onCancel={onCancel}
      okText="创建到日程"
      cancelText="取消"
      confirmLoading={submitting}
      onOk={() => {
        if (!range) return;
        onSubmit({
          title,
          description,
          start_at: toLocalISO(range[0]),
          end_at: toLocalISO(range[1]),
          location,
          participants,
          event_type: eventType
        });
      }}
      width={640}
      destroyOnHidden
    >
      <div className="space-y-3 pt-1">
        <div>
          <div className="text-[12px] text-slate-500 mb-1">任务标题</div>
          <Input value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div>
          <div className="text-[12px] text-slate-500 mb-1">时间</div>
          <DatePicker.RangePicker
            showTime
            className="w-full"
            value={range}
            onChange={(v) => setRange(v as [Dayjs, Dayjs] | null)}
            format="YYYY-MM-DD HH:mm"
          />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <div className="text-[12px] text-slate-500 mb-1">地点</div>
            <Input value={location} onChange={(e) => setLocation(e.target.value)} placeholder="会议室 / 线上" />
          </div>
          <div>
            <div className="text-[12px] text-slate-500 mb-1">类型</div>
            <Select
              className="w-full"
              value={eventType}
              onChange={setEventType}
              options={[
                { value: "my", label: "我的日程" },
                { value: "team", label: "团队日程" },
                { value: "room", label: "会议室" },
                { value: "important", label: "重要事项" }
              ]}
            />
          </div>
        </div>
        <div>
          <div className="text-[12px] text-slate-500 mb-1">参与人</div>
          <Input value={participants} onChange={(e) => setParticipants(e.target.value)} />
        </div>
        <div>
          <div className="text-[12px] text-slate-500 mb-1">备注</div>
          <Input.TextArea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            autoSize={{ minRows: 4, maxRows: 8 }}
          />
        </div>
      </div>
    </Modal>
  );
}
