import { lazy, Suspense } from "react";
import { Spin } from "antd";
import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import RoleChangeGuard from "./components/Auth/RoleChangeGuard";
import MainLayout from "./components/Layout/MainLayout";
import { useAuthStore, isValidAuthToken } from "./stores/auth";
import { canAccessPath, defaultHomeForRole } from "./constants/roles";

const LoginPage = lazy(() => import("./pages/Login"));
const RegisterPage = lazy(() => import("./pages/Register"));
const HomePage = lazy(() => import("./pages/Home"));
const TutorialPage = lazy(() => import("./pages/Tutorial"));
const OperationsPage = lazy(() => import("./pages/Operations"));
const MemoryPage = lazy(() => import("./pages/Memory"));
const CollaborationPage = lazy(() => import("./pages/Collaboration"));
const AssistantPage = lazy(() => import("./pages/Assistant"));
const PPTPage = lazy(() => import("./pages/PPT"));
const SharePage = lazy(() => import("./pages/Share"));
const WorkflowPage = lazy(() => import("./pages/Workflow"));
const EmailPage = lazy(() => import("./pages/Email"));
/** 日程页由 MainLayout 保活挂载（会议进行中切走路由不卸载 WebRTC） */
function CalendarRouteSlot() {
  return null;
}
const OAPage = lazy(() => import("./pages/OA"));
const MultiAgentPage = lazy(() => import("./pages/MultiAgent"));
const ExcelPage = lazy(() => import("./pages/Excel"));
const DataAnalysisPage = lazy(() => import("./pages/DataAnalysis"));
const RagPage = lazy(() => import("./pages/RAG"));
const BrowserAgentPage = lazy(() => import("./pages/BrowserAgent"));
const IntegrationPage = lazy(() => import("./pages/Integration"));
const VisualizationPage = lazy(() => import("./pages/Visualization"));
const SettingsPage = lazy(() => import("./pages/Settings"));
const ProfilePage = lazy(() => import("./pages/Profile"));
const AttendancePage = lazy(() => import("./pages/Attendance"));
const MobileReviewPage = lazy(() => import("./pages/MobileReview"));
const MobileObservePage = lazy(() => import("./pages/MobileObserve"));
const MobileDispatchPage = lazy(() => import("./pages/MobileDispatch"));
const MobileAdjudicatePage = lazy(() => import("./pages/MobileAdjudicate"));
const DispatchPage = lazy(() => import("./pages/Dispatch"));

function RequireAuth() {
  const token = useAuthStore((s) => s.token);
  const logout = useAuthStore((s) => s.logout);
  if (!isValidAuthToken(token)) {
    if (token) logout();
    return <Navigate to="/login" replace />;
  }
  return (
    <>
      <RoleChangeGuard />
      <Outlet />
    </>
  );
}

function RequirePerm() {
  const location = useLocation();
  const user = useAuthStore((s) => s.user);
  if (!canAccessPath(user?.permissions, location.pathname)) {
    return <Navigate to={defaultHomeForRole(user?.role)} replace />;
  }
  return <Outlet />;
}

export default function App() {
  return (
    <Suspense fallback={<div className="min-h-screen flex items-center justify-center"><Spin size="large" /></div>}>
      <Routes>
      <Route path="/share/:token" element={<SharePage />} />
      <Route path="/" element={<Navigate to="/login" replace />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />

      <Route element={<RequireAuth />}>
        <Route element={<RequirePerm />}>
          {/* 移动端：任务编排 / 观测 / 人审 */}
          <Route path="/m/dispatch" element={<MobileDispatchPage />} />
          <Route path="/m/adjudicate" element={<MobileAdjudicatePage />} />
          <Route path="/m/observe" element={<MobileObservePage />} />
          <Route path="/m/review" element={<MobileReviewPage />} />
          <Route element={<MainLayout />}>
            <Route path="/home" element={<HomePage />} />
            <Route path="/tutorial" element={<TutorialPage />} />
            <Route path="/operations" element={<OperationsPage />} />
            <Route path="/memory" element={<MemoryPage />} />
            <Route path="/collaboration" element={<CollaborationPage />} />
            <Route path="/assistant" element={<AssistantPage />} />
            <Route path="/workflow" element={<WorkflowPage />} />
            <Route path="/dispatch" element={<DispatchPage />} />
            <Route path="/multi-agent" element={<MultiAgentPage />} />
            <Route path="/email" element={<EmailPage />} />
            <Route path="/calendar" element={<CalendarRouteSlot />} />
            <Route path="/oa" element={<OAPage />} />
            <Route path="/attendance" element={<AttendancePage />} />
            <Route path="/rag" element={<RagPage />} />
            <Route path="/browser-agent" element={<BrowserAgentPage />} />
            <Route path="/excel" element={<ExcelPage />} />
            <Route path="/data" element={<DataAnalysisPage />} />
            <Route path="/ppt" element={<PPTPage />} />
            <Route path="/integration" element={<IntegrationPage />} />
            <Route path="/viz" element={<VisualizationPage />} />
            <Route path="/visualization" element={<Navigate to="/viz" replace />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/profile" element={<ProfilePage />} />
            <Route path="*" element={<Navigate to="/home" replace />} />
          </Route>
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    </Suspense>
  );
}
