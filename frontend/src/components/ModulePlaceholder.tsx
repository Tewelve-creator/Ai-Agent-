import { Card, Tag, Typography } from "antd";

export default function ModulePlaceholder({ title, owner }: { title: string; owner: string }) {
  return (
    <div>
      <Typography.Title level={2}>{title}</Typography.Title>
      <Typography.Paragraph type="secondary">
        当前为项目骨架页，请在对应业务目录中继续开发。
      </Typography.Paragraph>
      <Card>
        <Tag color="blue">负责人：{owner}</Tag>
        <div className="mt-4 text-slate-500">
          建议按「页面 → API → Service → Agent/Tool → 联调」顺序实现。
        </div>
      </Card>
    </div>
  );
}
