// Excel 模块全局状态（王瑞负责）
// 记录当前选中的文件与 Sheet，供预览/统计/图表共享
import { create } from "zustand";

type ExcelState = {
  fileId?: string;
  fileName?: string;
  sheetNames: string[];
  activeSheet?: string;
  /** 上传成功后设置当前文件 */
  setFile: (fileId: string, fileName: string, sheetNames: string[], activeSheet?: string) => void;
  setActiveSheet: (sheet: string) => void;
  reset: () => void;
};

export const useExcelStore = create<ExcelState>((set) => ({
  sheetNames: [],
  setFile: (fileId, fileName, sheetNames, activeSheet) =>
    set({ fileId, fileName, sheetNames, activeSheet: activeSheet ?? sheetNames[0] }),
  setActiveSheet: (activeSheet) => set({ activeSheet }),
  reset: () => set({ fileId: undefined, fileName: undefined, sheetNames: [], activeSheet: undefined })
}));
