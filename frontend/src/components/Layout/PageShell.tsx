import type { ReactNode } from "react";
import { Space, Typography } from "antd";

/**
 * 统一业务页面骨架
 * ------------------------------------------------------------
 * 页头：大标题 + 副标题 + 右侧操作按钮
 * 主体：100% 宽的全宽卡片纵向排列，纵向撑满剩余高度
 *
 * 用法：
 *   <PageShell>
 *     <PageHeader title="标题" subtitle="副标题" extra={<Button>操作</Button>} />
 *     <PageBody>
 *       <PageCard title="区块" extra={<Button>刷新</Button>}>...</PageCard>
 *     </PageBody>
 *   </PageShell>
 */

type PageShellProps = {
  children: ReactNode;
  className?: string;
};

export function PageShell({ children, className = "" }: PageShellProps) {
  return (
    <div className={`page-shell w-full min-h-full flex flex-col gap-4 ${className}`.trim()}>
      {children}
    </div>
  );
}

type PageHeaderProps = {
  title: ReactNode;
  subtitle?: ReactNode;
  extra?: ReactNode;
  /** 页头内部的附加信息（如状态标签） */
  children?: ReactNode;
  className?: string;
};

export function PageHeader({ title, subtitle, extra, children, className = "" }: PageHeaderProps) {
  return (
    <header
      className={`page-header shrink-0 rounded-xl border border-slate-200 bg-white px-4 py-3 flex flex-wrap items-center justify-between gap-3 ${className}`.trim()}
    >
      <div className="min-w-0">
        <Typography.Title level={4} className="!mb-0 !text-[20px] !leading-7 !font-semibold !text-slate-800">
          {title}
        </Typography.Title>
        {subtitle ? <div className="page-header-subtitle text-xs text-slate-400 mt-1">{subtitle}</div> : null}
        {children}
      </div>
      {extra ? (
        <Space wrap size={8} className="shrink-0">
          {extra}
        </Space>
      ) : null}
    </header>
  );
}

type PageBodyProps = {
  children: ReactNode;
  className?: string;
};

/** 主体区域：撑满剩余高度，卡片纵向排列 */
export function PageBody({ children, className = "" }: PageBodyProps) {
  return <div className={`page-body flex-1 min-h-0 flex flex-col gap-4 ${className}`.trim()}>{children}</div>;
}

type PageCardProps = {
  children: ReactNode;
  title?: ReactNode;
  extra?: ReactNode;
  className?: string;
  bodyClassName?: string;
  /** 该卡片是否吃掉剩余高度（表格类卡片建议开启） */
  fill?: boolean;
};

/** 全宽内容卡片 */
export function PageCard({ children, title, extra, className = "", bodyClassName = "", fill = false }: PageCardProps) {
  return (
    <section
      className={`page-card w-full rounded-xl border border-slate-200 bg-white ${
        fill ? "flex-1 min-h-0 flex flex-col" : ""
      } ${className}`.trim()}
    >
      {title || extra ? (
        <div className="shrink-0 flex flex-wrap items-center justify-between gap-3 px-4 pt-3 pb-2">
          <div className="text-sm font-semibold text-slate-800">{title}</div>
          {extra ? <Space wrap size={8}>{extra}</Space> : null}
        </div>
      ) : null}
      <div className={`px-4 pb-4 ${fill ? "flex-1 min-h-0" : ""} ${bodyClassName}`.trim()}>{children}</div>
    </section>
  );
}

export default PageShell;
