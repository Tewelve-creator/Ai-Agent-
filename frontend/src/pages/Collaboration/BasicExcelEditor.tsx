import { Button, Input, Select, Tag } from "antd";

type FieldType = "text" | "number" | "currency" | "date" | "status";
type Snapshot = { rows: number; columns: number; cells: Record<string, string>; fieldTypes: Record<string, FieldType>; frozenRows: number };
type Collaborator = { id: string; name: string; cell?: string };

type Props = {
  data: Snapshot;
  canWrite: boolean;
  activeCell: string;
  collaborators: Collaborator[];
  filter: string;
  fieldType: FieldType;
  onFilter: (value: string) => void;
  onFocus: (row: number, column: number) => void;
  onBlur: () => void;
  onChange: (row: number, column: number, value: string) => void;
  onAddRow: () => void;
  onAddColumn: () => void;
  onSort: (direction: "asc" | "desc") => void;
  onFieldType: (value: FieldType) => void;
};

const columnName = (index: number) => String.fromCharCode(65 + index);
const cellAddress = (row: number, column: number) => `${columnName(column)}${row + 1}`;
const cellKey = (address: string) => {
  const match = /^([A-Z]+)(\d+)$/i.exec(address.trim());
  if (!match) return "";
  return `${Number(match[2]) - 1}:${match[1].toUpperCase().charCodeAt(0) - 65}`;
};
const numeric = (value: string | undefined) => {
  const parsed = Number(String(value || "").replace(/[,￥$]/g, ""));
  return Number.isFinite(parsed) ? parsed : 0;
};

function calculate(value: string, cells: Record<string, string>): string {
  if (!value.startsWith("=")) return value;
  const expression = value.slice(1).trim().toUpperCase();
  const rangeValues = (range: string) => {
    const [first, last = first] = range.split(":");
    const from = /^([A-Z])(\d+)$/.exec(first); const to = /^([A-Z])(\d+)$/.exec(last);
    if (!from || !to) return [];
    const output: number[] = [];
    for (let row = Number(from[2]); row <= Number(to[2]); row += 1) for (let column = from[1].charCodeAt(0); column <= to[1].charCodeAt(0); column += 1) output.push(numeric(cells[`${row - 1}:${column - 65}`]));
    return output;
  };
  const aggregate = /^(SUM|AVERAGE|COUNT|MIN|MAX)\(([A-Z]\d+(?::[A-Z]\d+)?)\)$/.exec(expression);
  if (aggregate) {
    const values = rangeValues(aggregate[2]);
    if (aggregate[1] === "COUNT") return String(values.filter(item => item !== 0).length);
    if (!values.length) return "0";
    const sum = values.reduce((total, item) => total + item, 0);
    if (aggregate[1] === "SUM") return String(sum);
    if (aggregate[1] === "AVERAGE") return String(Number((sum / values.length).toFixed(2)));
    return String(aggregate[1] === "MIN" ? Math.min(...values) : Math.max(...values));
  }
  // Basic arithmetic is intentionally restricted to numbers, operators and cell references.
  const safeExpression = expression.replace(/[A-Z]+\d+/g, ref => String(numeric(cells[cellKey(ref)])));
  if (!/^[\d.\s()+\-*/]+$/.test(safeExpression)) return "#公式";
  try { return String(Function(`"use strict"; return (${safeExpression})`)()); } catch { return "#公式"; }
}

export default function BasicExcelEditor({ data, canWrite, activeCell, collaborators, filter, fieldType, onFilter, onFocus, onBlur, onChange, onAddRow, onAddColumn, onSort, onFieldType }: Props) {
  const query = filter.trim().toLocaleLowerCase();
  const rows = Array.from({ length: data.rows }, (_, row) => row).filter(row => row === 0 || !query || Array.from({ length: data.columns }, (_, column) => data.cells[`${row}:${column}`] || "").some(value => value.toLocaleLowerCase().includes(query)));
  const activeColumn = activeCell.replace(/[0-9]/g, "") || "A";
  const selectedColumn = Math.max(0, activeColumn.charCodeAt(0) - 65);
  const values = rows.slice(1).map(row => numeric(data.cells[`${row}:${selectedColumn}`])).filter(value => value !== 0);
  const total = values.reduce((sum, value) => sum + value, 0);
  const activeMatch = /^([A-Z])(\d+)$/.exec(activeCell);
  const activeRow = activeMatch ? Number(activeMatch[2]) - 1 : -1;
  const activeColumnIndex = activeMatch ? activeMatch[1].charCodeAt(0) - 65 : -1;
  const activeValue = activeRow >= 0 && activeColumnIndex >= 0 ? data.cells[`${activeRow}:${activeColumnIndex}`] || "" : "";
  return <div className="basic-excel" aria-label="协作 Excel 编辑器">
    <div className="basic-excel-tools">
      <Input value={filter} onChange={event => onFilter(event.target.value)} placeholder="筛选当前表格" allowClear aria-label="筛选当前表格" />
      <Select value={fieldType} aria-label="当前列字段类型" options={[{ value: "text", label: "文本" }, { value: "number", label: "数字" }, { value: "currency", label: "金额" }, { value: "date", label: "日期" }, { value: "status", label: "状态" }]} onChange={onFieldType} />
      <Button onClick={() => onSort("asc")}>当前列升序</Button><Button onClick={() => onSort("desc")}>降序</Button>
      {canWrite && <><Button type="primary" onClick={onAddRow}>新增一行</Button><Button onClick={onAddColumn} disabled={data.columns >= 26}>新增一列</Button></>}
      <Tag color="blue">首行冻结</Tag>
      <span>当前列 {activeColumn}：数值 {values.length} · 合计 {total.toLocaleString()} · 均值 {values.length ? (total / values.length).toFixed(2) : "0.00"}</span>
    </div>
    <div className="basic-excel-formula"><b>fx</b><span>{activeCell || "选择单元格"}</span>{activeCell && <Input value={activeValue} disabled={!canWrite} aria-label="公式编辑栏" placeholder="输入数值或公式" onChange={event => onChange(activeRow, activeColumnIndex, event.target.value)} />}<small>支持 =SUM(E2:E8)、=AVERAGE(E2:E8)、=A2+B2 等公式</small></div>
    <div className="basic-excel-grid"><table><thead><tr><th>#</th>{Array.from({ length: data.columns }, (_, column) => <th key={column}>{columnName(column)}</th>)}</tr></thead><tbody>{rows.map(row => <tr key={row}><th>{row + 1}</th>{Array.from({ length: data.columns }, (_, column) => {
      const address = cellAddress(row, column); const raw = data.cells[`${row}:${column}`] || ""; const remote = collaborators.find(person => person.cell === address); const editing = activeCell === address;
      const type = data.fieldTypes[columnName(column)] || "text";
      return <td key={column} className={editing ? "is-editing" : remote ? "is-remote" : ""} data-editor={remote ? `${remote.name} 正在编辑` : undefined}>
        {type === "status" && editing ? <Select value={raw || undefined} placeholder="选择状态" options={[{ value: "未开始", label: "未开始" }, { value: "进行中", label: "进行中" }, { value: "待验收", label: "待验收" }, { value: "已完成", label: "已完成" }]} onFocus={() => onFocus(row, column)} onBlur={onBlur} onChange={value => onChange(row, column, value)} /> : <Input type={type === "date" ? "date" : type === "number" || type === "currency" ? "text" : "text"} value={editing ? raw : calculate(raw, data.cells)} disabled={!canWrite} aria-label={address} onFocus={() => onFocus(row, column)} onBlur={onBlur} onChange={event => onChange(row, column, event.target.value)} placeholder={type === "currency" ? "金额" : undefined} />}
      </td>;
    })}</tr>)}</tbody></table></div>
  </div>;
}
