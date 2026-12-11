import { useEffect } from "react";
import { Button, Divider, Tooltip } from "antd";
import { BoldOutlined, ClearOutlined, ItalicOutlined, LinkOutlined, OrderedListOutlined, PictureOutlined, RedoOutlined, TableOutlined, UndoOutlined, UnorderedListOutlined } from "@ant-design/icons";
import { EditorContent, useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Image from "@tiptap/extension-image";
import Link from "@tiptap/extension-link";
import Placeholder from "@tiptap/extension-placeholder";
import TaskList from "@tiptap/extension-task-list";
import TaskItem from "@tiptap/extension-task-item";
import { Table, TableRow, TableCell, TableHeader } from "@tiptap/extension-table";

type Props = { value: string; disabled?: boolean; onChange: (html: string) => void };

function escapeHtml(value: string) {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// Earlier templates were stored as Markdown. Keep those documents readable when
// they are opened in the rich-text editor, then persist normal TipTap HTML.
function documentHtml(value: string) {
  if (!value.trim() || /<\/?[a-z][\s\S]*>/i.test(value)) return value || "<p></p>";
  return value.split(/\n{2,}/).map(block => {
    const text = escapeHtml(block.trim());
    if (text.startsWith("# ")) return `<h1>${text.slice(2)}</h1>`;
    if (text.startsWith("## ")) return `<h2>${text.slice(3)}</h2>`;
    if (text.startsWith("### ")) return `<h3>${text.slice(4)}</h3>`;
    if (text.split("\n").every(line => /^- \[ \] /.test(line))) return `<ul data-type="taskList">${text.split("\n").map(line => `<li data-type="taskItem" data-checked="false"><label><input type="checkbox"><span></span></label><div><p>${line.slice(6)}</p></div></li>`).join("")}</ul>`;
    if (text.split("\n").every(line => /^- /.test(line))) return `<ul>${text.split("\n").map(line => `<li>${line.slice(2)}</li>`).join("")}</ul>`;
    if (text.split("\n").every(line => /^\d+\. /.test(line))) return `<ol>${text.split("\n").map(line => `<li>${line.replace(/^\d+\. /, "")}</li>`).join("")}</ol>`;
    return `<p>${text.replace(/\n/g, "<br>")}</p>`;
  }).join("");
}

export default function RichDocumentEditor({ value, disabled = false, onChange }: Props) {
  const editor = useEditor({
    extensions: [StarterKit, Image, Link.configure({ openOnClick: false }), Placeholder.configure({ placeholder: "从这里开始共同撰写。支持标题、清单、表格、链接和图片。" }), TaskList, TaskItem.configure({ nested: true }), Table.configure({ resizable: true }), TableRow, TableHeader, TableCell],
    content: documentHtml(value),
    editable: !disabled,
    onUpdate: ({ editor: current }) => onChange(current.getHTML()),
  });
  useEffect(() => { const next = documentHtml(value); if (editor && next !== editor.getHTML()) editor.commands.setContent(next, { emitUpdate: false }); }, [editor, value]);
  useEffect(() => { editor?.setEditable(!disabled); }, [editor, disabled]);
  if (!editor) return null;
  const setLink = () => { const href = window.prompt("输入链接地址"); if (href) editor.chain().focus().extendMarkRange("link").setLink({ href }).run(); };
  const addImage = () => { const src = window.prompt("输入图片地址（可先将图片上传到项目资料库）"); if (src) editor.chain().focus().setImage({ src }).run(); };
  return <div className={`rich-editor ${disabled ? "is-readonly" : ""}`}>
    {!disabled && <div className="rich-editor-toolbar" aria-label="文档格式工具">
      <Tooltip title="撤销"><Button size="small" icon={<UndoOutlined />} aria-label="撤销" disabled={!editor.can().undo()} onClick={() => editor.chain().focus().undo().run()} /></Tooltip><Tooltip title="重做"><Button size="small" icon={<RedoOutlined />} aria-label="重做" disabled={!editor.can().redo()} onClick={() => editor.chain().focus().redo().run()} /></Tooltip>
      <Divider type="vertical" /><Tooltip title="正文"><Button size="small" type={editor.isActive("paragraph") ? "primary" : "default"} onClick={() => editor.chain().focus().setParagraph().run()}>正文</Button></Tooltip>
      {([1, 2, 3] as const).map(level => <Button key={level} size="small" type={editor.isActive("heading", { level }) ? "primary" : "default"} onClick={() => editor.chain().focus().toggleHeading({ level }).run()}>H{level}</Button>)}
      <Divider type="vertical" /><Button size="small" icon={<BoldOutlined />} aria-label="加粗" type={editor.isActive("bold") ? "primary" : "default"} onClick={() => editor.chain().focus().toggleBold().run()} /><Button size="small" icon={<ItalicOutlined />} aria-label="斜体" type={editor.isActive("italic") ? "primary" : "default"} onClick={() => editor.chain().focus().toggleItalic().run()} /><Tooltip title="清除格式"><Button size="small" icon={<ClearOutlined />} aria-label="清除格式" onClick={() => editor.chain().focus().unsetAllMarks().clearNodes().run()} /></Tooltip>
      <Divider type="vertical" /><Button size="small" icon={<UnorderedListOutlined />} aria-label="无序清单" type={editor.isActive("bulletList") ? "primary" : "default"} onClick={() => editor.chain().focus().toggleBulletList().run()} /><Button size="small" icon={<OrderedListOutlined />} aria-label="编号清单" type={editor.isActive("orderedList") ? "primary" : "default"} onClick={() => editor.chain().focus().toggleOrderedList().run()} /><Button size="small" onClick={() => editor.chain().focus().toggleTaskList().run()}>待办</Button>
      <Divider type="vertical" /><Button size="small" type={editor.isActive("blockquote") ? "primary" : "default"} onClick={() => editor.chain().focus().toggleBlockquote().run()}>引用</Button><Button size="small" onClick={() => editor.chain().focus().setHorizontalRule().run()}>分隔线</Button>
      <Divider type="vertical" /><Button size="small" icon={<LinkOutlined />} aria-label="插入链接" onClick={setLink} /><Button size="small" icon={<PictureOutlined />} aria-label="插入图片" onClick={addImage} /><Button size="small" icon={<TableOutlined />} aria-label="插入表格" onClick={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}>表格</Button>{editor.isActive("table") && <><Button size="small" onClick={() => editor.chain().focus().addRowAfter().run()}>加行</Button><Button size="small" onClick={() => editor.chain().focus().addColumnAfter().run()}>加列</Button><Button size="small" danger onClick={() => editor.chain().focus().deleteTable().run()}>删表</Button></>}
    </div>}
    <EditorContent editor={editor} />
  </div>;
}
