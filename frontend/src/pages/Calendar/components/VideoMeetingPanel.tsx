import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import { createPortal } from "react-dom";
import { Alert, Button, Input, Modal, Popconfirm, Spin, message } from "antd";
import {
  AudioMutedOutlined,
  AudioOutlined,
  CloseOutlined,
  CompressOutlined,
  CopyOutlined,
  CrownOutlined,
  DeleteOutlined,
  DesktopOutlined,
  ExpandOutlined,
  FileTextOutlined,
  HistoryOutlined,
  LeftOutlined,
  LogoutOutlined,
  MessageOutlined,
  PlayCircleOutlined,
  RightOutlined,
  SmileOutlined,
  TeamOutlined,
  UserOutlined,
  UserSwitchOutlined,
  VideoCameraOutlined
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs, { type Dayjs } from "dayjs";
import {
  createInstantVideo,
  deleteVideoSession,
  fetchVideoHistory,
  fetchVideoIce,
  fetchVideoRecordingBlob,
  fetchVideoRoom,
  fetchVideoRoomByCode,
  generateVideoMinutes,
  saveVideoSession
} from "../../../services/calendar";
import type { VideoRoom, VideoSession } from "../../../types/calendar";
import { ensureOwnerAuth } from "../../../utils/ownerId";
import { useAuthStore } from "../../../stores/auth";
import { useVideoMeetingUiStore } from "../../../stores/videoMeeting";
import { hasPermission } from "../../../constants/roles";

type Props = {
  day: Dayjs;
  accountEmail: string;
  displayName: string;
  /** 右侧切到 AI 助手时：会议中强制小窗，避免误以为已断开 */
  preferPip?: boolean;
  pendingJoinEventId?: number | null;
  pendingJoinCode?: string | null;
  onPendingJoinConsumed?: () => void;
};

type RemotePeer = {
  peerId: string;
  displayName: string;
  isHost?: boolean;
  stream?: MediaStream;
  /** 对方是否开启摄像头；false 时显示头像，避免黑块 */
  camOn?: boolean;
  micOn?: boolean;
  /** 对方正在共享屏幕：不镜像、主画面优先 */
  sharing?: boolean;
};

type FloatingReaction = {
  id: string;
  emoji: string;
  fromName: string;
  x: number;
};

type ChatMessage = {
  id: string;
  peerId: string;
  fromName: string;
  roleLabel: string;
  text: string;
  ts: number;
  self?: boolean;
  /** room=全员；private=私聊 */
  scope: "room" | "private";
  /** 私聊对方 peerId */
  peerWith?: string;
};

/** 阶段纪要：全局监听时每 5 分钟生成一份 */
type MinutesSegment = {
  index: number;
  atMs: number;
  markdown: string;
  source: string;
};

/** 发言动态：全局监听采集「谁在何时发言」 */
type SpeechEvent = { name: string; atMs: number };

/** 阶段纪要输出间隔：5 分钟 */
const MINUTES_INTERVAL_MS = 5 * 60 * 1000;

type MeetSidePanel = "chat" | "minutes" | null;

type StartMeetingOpts = {
  askMedia?: boolean;
  /** 刷新后恢复：沿用原 peer_id，让服务端回收席位并与对端重新握手 */
  resumePeerId?: string;
  /** 恢复/指定设备开关；提供时不再弹窗询问 */
  mediaPref?: { audio: boolean; video: boolean };
  startedAt?: number;
};

/**
 * 刷新页面不丢会议：会议状态存 sessionStorage（当前标签页有效、刷新不清空）。
 * 只对「本标签页正在进行的会议」生效，新开标签页不会误恢复。
 */
const MEETING_RESUME_KEY = "aioffice.video.meeting.resume";
type MeetingResume = {
  room: VideoRoom;
  peerId: string;
  displayName: string;
  camOn: boolean;
  micOn: boolean;
  joinedAt: number;
  savedAt: number;
  /** 纪要全局监听状态 */
  minutesOn?: boolean;
  minutesSegments?: MinutesSegment[];
  speechLog?: SpeechEvent[];
  chatMessages?: ChatMessage[];
};

function readMeetingResume(): MeetingResume | null {
  try {
    const raw = sessionStorage.getItem(MEETING_RESUME_KEY);
    if (!raw) return null;
    const data = JSON.parse(raw) as MeetingResume;
    if (!data?.room?.room_name || !data.peerId || !data.joinedAt) return null;
    // 12 小时前的残留状态不再恢复，避免隔天误入会
    if (Date.now() - data.savedAt > 12 * 60 * 60 * 1000) {
      sessionStorage.removeItem(MEETING_RESUME_KEY);
      return null;
    }
    return data;
  } catch {
    return null;
  }
}

function writeMeetingResume(data: MeetingResume) {
  try {
    sessionStorage.setItem(MEETING_RESUME_KEY, JSON.stringify(data));
  } catch {
    /* 隐私模式 / 配额超限：忽略 */
  }
}

function clearMeetingResume() {
  try {
    sessionStorage.removeItem(MEETING_RESUME_KEY);
  } catch {
    /* ignore */
  }
}

const MEET_EMOJIS = ["👍", "👏", "❤️", "😂", "🎉", "👋", "🔥", "✅"] as const;

/** 开始前 15 分钟～结束后 30 分钟可入会 */
export function isMeetingJoinable(startAt: string, endAt: string, now = dayjs()) {
  const start = dayjs(startAt);
  const end = dayjs(endAt);
  if (!start.isValid() || !end.isValid()) return false;
  return now.isAfter(start.subtract(15, "minute")) && now.isBefore(end.add(30, "minute"));
}

export function meetingJoinHint(startAt: string, endAt: string, now = dayjs()) {
  const start = dayjs(startAt);
  const end = dayjs(endAt);
  if (now.isBefore(start.subtract(15, "minute"))) {
    return `未开始，请于 ${start.format("MM-DD HH:mm")} 前后入会`;
  }
  if (now.isAfter(end.add(30, "minute"))) return "会议已结束";
  if (now.isBefore(start)) return "即将开始，可提前入会";
  if (now.isBefore(end) || now.isSame(end)) return "进行中";
  return "已过结束时间，仍可短暂入会";
}

function can(perms: string[] | undefined, key: string) {
  return hasPermission(perms, key);
}

function initialOf(name: string) {
  const s = (name || "用").trim();
  // 「员工 · 尾号5867」取角色首字
  const rolePart = s.split(/[·•]/)[0]?.trim() || s;
  return rolePart.slice(0, 1).toUpperCase();
}

function formatMeetingCode(code?: string | null) {
  const digits = String(code || "").replace(/\D/g, "");
  if (digits.length !== 9) return digits;
  return `${digits.slice(0, 3)} ${digits.slice(3, 6)} ${digits.slice(6)}`;
}

function meetingCodeOf(room: VideoRoom) {
  const raw = String(room.meeting_code || "").replace(/\D/g, "");
  if (raw.length >= 1 && raw.length <= 9) {
    const padded = raw.padStart(9, "0");
    if (/^\d{9}$/.test(padded)) return padded;
  }
  const m = /^aioffice-m-(\d{9})$/.exec(room.room_name || "");
  return m?.[1] || "";
}

function defaultPipPos() {
  const w = 280;
  const h = 220;
  const x = Math.max(12, window.innerWidth - w - 20);
  const y = Math.max(12, window.innerHeight - h - 20);
  return { x, y };
}

function clampPipPos(x: number, y: number) {
  const w = 280;
  const h = 220;
  const maxX = Math.max(12, window.innerWidth - w - 12);
  const maxY = Math.max(12, window.innerHeight - h - 12);
  return {
    x: Math.min(maxX, Math.max(12, x)),
    y: Math.min(maxY, Math.max(12, y))
  };
}

function MeetCreateFx({
  title,
  detail,
  compact
}: {
  title: string;
  detail?: string;
  compact?: boolean;
}) {
  const step =
    detail?.includes("连接") ? 2 : detail?.includes("获取") || detail?.includes("摄像头") ? 1 : 0;
  return (
    <div className={`meet-boot${compact ? " is-compact" : ""}`} role="status" aria-live="polite">
      <div className="meet-boot-aura" aria-hidden>
        <span className="meet-boot-blob is-a" />
        <span className="meet-boot-blob is-b" />
        <span className="meet-boot-grid" />
      </div>
      <div className="meet-boot-panel">
        <div className="meet-boot-mark" aria-hidden>
          <span className="meet-boot-ring is-outer" />
          <span className="meet-boot-ring is-inner" />
          <span className="meet-boot-core">
            <VideoCameraOutlined />
          </span>
        </div>
        <div className="meet-boot-kicker">AIOFFICE MEET</div>
        <strong className="meet-boot-title">{title || "办公会议室正在创建"}</strong>
        <p className="meet-boot-detail">{detail || "正在准备会议室与音视频设备…"}</p>
        <div className="meet-boot-steps" aria-hidden>
          {["创建房间", "设备授权", "进入会场"].map((label, i) => (
            <span key={label} className={`meet-boot-step${i <= step ? " is-on" : ""}${i === step ? " is-current" : ""}`}>
              <i />
              <em>{label}</em>
            </span>
          ))}
        </div>
        <div className="meet-boot-bar" aria-hidden>
          <span style={{ width: `${28 + step * 34}%` }} />
        </div>
      </div>
    </div>
  );
}

function formatElapsed(sec: number) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function signalUrl(
  roomName: string,
  ownerId: string,
  ticket: string,
  displayName: string,
  role?: string,
  peerId?: string
) {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const qs = new URLSearchParams({
    owner_id: ownerId,
    ticket,
    display_name: displayName || "用户",
    role: role || "employee"
  });
  if (peerId) qs.set("peer_id", peerId);
  return `${proto}//${window.location.host}/api/v1/calendar/video/ws/${encodeURIComponent(roomName)}?${qs}`;
}

const FALLBACK_ICE: RTCIceServer[] = [
  { urls: "stun:stun.l.google.com:19302" },
  { urls: "stun:stun1.l.google.com:19302" }
];

/** 对方用局域网 IP / 正式域名打开时，把本机 TURN 改成当前主机，避免连到对方自己的 127.0.0.1 */
function rewriteIceUrlsForClient(urls: string | string[]): string | string[] {
  const host = typeof window !== "undefined" ? window.location.hostname : "";
  if (!host || host === "localhost" || host === "127.0.0.1") return urls;
  const rewrite = (u: string) => u.replace(/\b(127\.0\.0\.1|localhost)\b/g, host);
  return Array.isArray(urls) ? urls.map(rewrite) : rewrite(urls);
}

function resolveIceServers(room?: VideoRoom | null, pref?: RTCIceServer[] | null): RTCIceServer[] {
  const raw = room?.ice_servers?.length ? room.ice_servers : pref;
  if (Array.isArray(raw) && raw.length > 0) {
    return raw.map((s) => ({
      urls: rewriteIceUrlsForClient(s.urls as string | string[]),
      username: s.username,
      credential: s.credential
    }));
  }
  return FALLBACK_ICE;
}

function isLanMeetingHintVisible() {
  if (typeof window === "undefined") return false;
  const host = window.location.hostname;
  return host !== "localhost" && host !== "127.0.0.1";
}

export default function VideoMeetingPanel({
  day,
  accountEmail,
  displayName,
  preferPip = false,
  pendingJoinEventId,
  pendingJoinCode,
  onPendingJoinConsumed
}: Props) {
  const queryClient = useQueryClient();
  const setMeetingSessionActive = useVideoMeetingUiStore((s) => s.setSessionActive);
  const permissions = useAuthStore((s) => s.user?.permissions);
  const role = useAuthStore((s) => s.user?.role);
  const canCreateMeeting = can(permissions, "meeting:create");
  const canShareScreen = can(permissions, "meeting:share");
  const canJoinMeeting = can(permissions, "meeting:join");
  const [active, setActive] = useState<VideoRoom | null>(null);
  const [instantTitle, setInstantTitle] = useState("即时视频会议");
  const [joinCodeInput, setJoinCodeInput] = useState("");
  const [status, setStatus] = useState("准备入会…");
  const [micOn, setMicOn] = useState(true);
  const [camOn, setCamOn] = useState(true);
  const [sharing, setSharing] = useState(false);
  const [remotes, setRemotes] = useState<RemotePeer[]>([]);
  const [elapsed, setElapsed] = useState(0);
  const [hostPeerId, setHostPeerId] = useState("");
  const [localPeerId, setLocalPeerId] = useState("");
  /** 手动点选主画面参会者；有人共享时自动切到共享者 */
  const [focusPeerId, setFocusPeerId] = useState<string | null>(null);
  const [hostMenu, setHostMenu] = useState<{
    x: number;
    y: number;
    peerId: string;
    name: string;
  } | null>(null);
  /** 当前音量最大的发言人，顶部提示「正在发言」 */
  const [activeSpeaker, setActiveSpeaker] = useState<{ id: string; name: string } | null>(null);
  const [emojiOpen, setEmojiOpen] = useState(false);
  const [minimized, setMinimized] = useState(false);
  /** 右侧参会者栏：展开=主持人+员工；收起=仅主画面，右侧出箭头可再展开 */
  const [railOpen, setRailOpen] = useState(true);
  const [pipPos, setPipPos] = useState<{ x: number; y: number } | null>(null);
  const [reactions, setReactions] = useState<FloatingReaction[]>([]);
  const [sidePanel, setSidePanel] = useState<MeetSidePanel>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [chatUnread, setChatUnread] = useState(0);
  /** null=全员聊天；peerId=与该参会者私聊 */
  const [chatTarget, setChatTarget] = useState<string | null>(null);
  const [minutesText, setMinutesText] = useState("");
  const [minutesLoading, setMinutesLoading] = useState(false);
  const [minutesSource, setMinutesSource] = useState("");
  /** 纪要全局监听：开启后每 5 分钟生成一段阶段纪要 */
  const [minutesOn, setMinutesOn] = useState(false);
  const [minutesSegments, setMinutesSegments] = useState<MinutesSegment[]>([]);
  const [minutesNextAt, setMinutesNextAt] = useState<number | null>(null);
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [summaryText, setSummaryText] = useState("");
  const [playSession, setPlaySession] = useState<VideoSession | null>(null);
  const [playUrl, setPlayUrl] = useState("");
  const [playLoading, setPlayLoading] = useState(false);
  const [createFx, setCreateFx] = useState(false);
  const [createFxText, setCreateFxText] = useState("办公会议室正在创建");
  /** 媒体流就绪世代：用于在 getUserMedia 之后重启电平检测 */
  const [mediaEpoch, setMediaEpoch] = useState(0);

  const localVideoRef = useRef<HTMLVideoElement | null>(null);
  const miniVideoRef = useRef<HTMLVideoElement | null>(null);
  const camPipRef = useRef<HTMLVideoElement | null>(null);
  const micBtnRef = useRef<HTMLButtonElement | null>(null);
  const pipMicBtnRef = useRef<HTMLButtonElement | null>(null);
  const localStreamRef = useRef<MediaStream | null>(null);
  const cameraTrackRef = useRef<MediaStreamTrack | null>(null);
  const screenTrackRef = useRef<MediaStreamTrack | null>(null);
  /** 原始采集轨（未遮罩）；对外发送的是 canvas 合成轨 */
  const screenRawTrackRef = useRef<MediaStreamTrack | null>(null);
  const shareComposeRafRef = useRef(0);
  const shareComposeVideoRef = useRef<HTMLVideoElement | null>(null);
  const shareComposeCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const peerIdRef = useRef("");
  const hostPeerIdRef = useRef("");
  const remoteEndedRef = useRef(false);
  const leaveFnRef = useRef<(opts?: { remoteEnded?: boolean }) => Promise<void>>(async () => undefined);
  const pcsRef = useRef<Map<string, RTCPeerConnection>>(new Map());
  /** ICE 在 remoteDescription 未就绪时先入队，避免候选被丢弃导致黑屏 */
  const pendingIceRef = useRef<Map<string, RTCIceCandidateInit[]>>(new Map());
  const makingOfferRef = useRef<Map<string, boolean>>(new Map());
  const remoteVideosRef = useRef<Map<string, HTMLVideoElement>>(new Map());
  /** 远端音频单独播放：video 必须 muted 才能绕过自动播放限制，否则会黑屏无声 */
  const remoteAudiosRef = useRef<Map<string, HTMLAudioElement>>(new Map());
  const politePeersRef = useRef<Map<string, boolean>>(new Map());
  const joinedAtRef = useRef<number | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  /** 合成录制：含远端画面/声音，回放可看到所有人 */
  const remotesRef = useRef<RemotePeer[]>([]);
  const recordRafRef = useRef(0);
  const recordCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const recordLocalVideoRef = useRef<HTMLVideoElement | null>(null);
  const recordPeerVideosRef = useRef<Map<string, HTMLVideoElement>>(new Map());
  const recordMixCtxRef = useRef<AudioContext | null>(null);
  const recordDestRef = useRef<MediaStreamAudioDestinationNode | null>(null);
  const recordAudioPeersRef = useRef<Set<string>>(new Set());
  const activeRef = useRef<VideoRoom | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const micRafRef = useRef(0);
  const micSmoothRef = useRef(0);
  const speakingRef = useRef(false);
  const sharingRef = useRef(false);
  const camOnRef = useRef(true);
  const micOnRef = useRef(true);
  const sharingStateRef = useRef(false);
  /** 摄像头联动：串行化跟随动作，连续开关时以最后一次目标为准 */
  const camSyncingRef = useRef(false);
  const camSyncPendingRef = useRef<boolean | null>(null);
  /** 本端主动离开/结束，避免 onclose 误触发重连或二次 leave */
  const intentionalCloseRef = useRef(false);
  const heartbeatTimerRef = useRef(0);
  const reconnectTimerRef = useRef(0);
  const reconnectAttemptRef = useRef(0);
  const speakerRafRef = useRef(0);
  const speakerLastIdRef = useRef("");
  const speakerHoldUntilRef = useRef(0);
  const preferredPeerIdRef = useRef("");
  const pipDragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    origX: number;
    origY: number;
    moved: boolean;
  } | null>(null);
  /** 刷新恢复只尝试一次，避免依赖变化重复入会 */
  const resumeAttemptedRef = useRef(false);
  /** 纪要全局监听：定时器与最新数据快照（定时器回调内需用 ref 读取最新值） */
  const minutesTimerRef = useRef<number | null>(null);
  const minutesOnRef = useRef(false);
  const minutesSegmentsRef = useRef<MinutesSegment[]>([]);
  const speechLogRef = useRef<SpeechEvent[]>([]);
  const chatMessagesRef = useRef<ChatMessage[]>([]);
  const elapsedRef = useRef(0);
  const displayNameRef = useRef(displayName);

  const historyQuery = useQuery({
    queryKey: ["calendar-video-history", accountEmail],
    queryFn: () => fetchVideoHistory(40),
    enabled: Boolean(accountEmail)
  });

  const iceQuery = useQuery({
    queryKey: ["calendar-video-ice"],
    queryFn: fetchVideoIce,
    enabled: Boolean(accountEmail),
    staleTime: 60_000
  });

  const historyItems = historyQuery.data?.items || [];
  const prefIce = iceQuery.data?.ice_servers;

  useEffect(() => {
    remotesRef.current = remotes;
  }, [remotes]);

  const stopCompositePipeline = () => {
    if (recordRafRef.current) {
      cancelAnimationFrame(recordRafRef.current);
      recordRafRef.current = 0;
    }
    recordCanvasRef.current = null;
    if (recordLocalVideoRef.current) {
      try {
        recordLocalVideoRef.current.pause();
      } catch {
        /* ignore */
      }
      recordLocalVideoRef.current.srcObject = null;
      recordLocalVideoRef.current = null;
    }
    recordPeerVideosRef.current.forEach((v) => {
      try {
        v.pause();
      } catch {
        /* ignore */
      }
      v.srcObject = null;
    });
    recordPeerVideosRef.current.clear();
    recordAudioPeersRef.current.clear();
    recordDestRef.current = null;
    if (recordMixCtxRef.current) {
      void recordMixCtxRef.current.close().catch(() => undefined);
      recordMixCtxRef.current = null;
    }
  };

  const syncRecordAudioMix = () => {
    const mixCtx = recordMixCtxRef.current;
    const dest = recordDestRef.current;
    if (!mixCtx || !dest || mixCtx.state === "closed") return;
    for (const p of remotesRef.current) {
      if (!p.stream || recordAudioPeersRef.current.has(p.peerId)) continue;
      const live = p.stream.getAudioTracks().filter((t) => t.readyState === "live");
      if (!live.length) continue;
      try {
        const src = mixCtx.createMediaStreamSource(new MediaStream(live));
        src.connect(dest);
        recordAudioPeersRef.current.add(p.peerId);
      } catch {
        /* ignore */
      }
    }
  };

  const startCompositeRecorder = (local: MediaStream) => {
    stopCompositePipeline();
    chunksRef.current = [];

    const canvas = document.createElement("canvas");
    canvas.width = 1280;
    canvas.height = 720;
    recordCanvasRef.current = canvas;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const localVid = document.createElement("video");
    localVid.muted = true;
    localVid.playsInline = true;
    localVid.autoplay = true;
    localVid.srcObject = local;
    void localVid.play().catch(() => undefined);
    recordLocalVideoRef.current = localVid;

    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const mixCtx = new AudioCtx();
    recordMixCtxRef.current = mixCtx;
    const dest = mixCtx.createMediaStreamDestination();
    recordDestRef.current = dest;
    try {
      const localAudio = local.getAudioTracks().filter((t) => t.readyState === "live");
      if (localAudio.length) {
        mixCtx.createMediaStreamSource(new MediaStream(localAudio)).connect(dest);
        recordAudioPeersRef.current.add("__local__");
      }
    } catch {
      /* ignore */
    }
    void mixCtx.resume().catch(() => undefined);

    const drawCover = (
      video: HTMLVideoElement,
      x: number,
      y: number,
      w: number,
      h: number
    ) => {
      const vw = video.videoWidth || 1;
      const vh = video.videoHeight || 1;
      const scale = Math.max(w / vw, h / vh);
      const dw = vw * scale;
      const dh = vh * scale;
      const dx = x + (w - dw) / 2;
      const dy = y + (h - dh) / 2;
      ctx.save();
      ctx.beginPath();
      ctx.rect(x, y, w, h);
      ctx.clip();
      ctx.drawImage(video, dx, dy, dw, dh);
      ctx.restore();
    };

    const paint = () => {
      if (!recordCanvasRef.current) return;
      syncRecordAudioMix();
      // 共享时本地预览可能空，优先用 localStream 对应 video；远端用隐藏 video
      const tiles: { video: HTMLVideoElement; label: string }[] = [];
      const localLive = localStreamRef.current;
      if (localLive && recordLocalVideoRef.current) {
        if (recordLocalVideoRef.current.srcObject !== localLive) {
          recordLocalVideoRef.current.srcObject = localLive;
          void recordLocalVideoRef.current.play().catch(() => undefined);
        }
        if (recordLocalVideoRef.current.videoWidth > 1) {
          tiles.push({
            video: recordLocalVideoRef.current,
            label: (displayName || "我").trim() || "我"
          });
        }
      }
      for (const p of remotesRef.current) {
        if (!p.stream) continue;
        let v = recordPeerVideosRef.current.get(p.peerId);
        if (!v) {
          v = document.createElement("video");
          v.muted = true;
          v.playsInline = true;
          v.autoplay = true;
          recordPeerVideosRef.current.set(p.peerId, v);
        }
        if (v.srcObject !== p.stream) {
          v.srcObject = p.stream;
          void v.play().catch(() => undefined);
        }
        if (v.videoWidth > 1) {
          tiles.push({ video: v, label: (p.displayName || "参会者").trim() || "参会者" });
        }
      }

      ctx.fillStyle = "#0b1220";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      const n = tiles.length;
      if (n === 0) {
        ctx.fillStyle = "#94a3b8";
        ctx.font = "600 28px system-ui,sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("会议录制中…", canvas.width / 2, canvas.height / 2);
      } else {
        const cols = n === 1 ? 1 : n <= 4 ? 2 : 3;
        const rows = Math.ceil(n / cols);
        const tw = canvas.width / cols;
        const th = canvas.height / rows;
        tiles.forEach((t, i) => {
          const col = i % cols;
          const row = Math.floor(i / cols);
          const x = col * tw;
          const y = row * th;
          drawCover(t.video, x, y, tw, th);
          ctx.fillStyle = "rgba(0,0,0,0.55)";
          ctx.fillRect(x, y + th - 32, tw, 32);
          ctx.fillStyle = "#fff";
          ctx.font = "600 14px system-ui,sans-serif";
          ctx.textAlign = "left";
          ctx.fillText(t.label.slice(0, 24), x + 10, y + th - 12);
        });
      }
      recordRafRef.current = requestAnimationFrame(paint);
    };
    recordRafRef.current = requestAnimationFrame(paint);

    const outStream = new MediaStream();
    try {
      const vTrack = canvas.captureStream(12).getVideoTracks()[0];
      if (vTrack) outStream.addTrack(vTrack);
    } catch {
      /* ignore */
    }
    dest.stream.getAudioTracks().forEach((t) => outStream.addTrack(t));

    const mimeCandidates = [
      "video/webm;codecs=vp9,opus",
      "video/webm;codecs=vp8,opus",
      "video/webm"
    ];
    const mime = mimeCandidates.find((m) => MediaRecorder.isTypeSupported(m)) || "";
    try {
      if (outStream.getTracks().length === 0) {
        recorderRef.current = null;
        return;
      }
      const rec = new MediaRecorder(outStream, mime ? { mimeType: mime } : undefined);
      rec.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      rec.start(1000);
      recorderRef.current = rec;
    } catch {
      recorderRef.current = null;
      stopCompositePipeline();
    }
  };

  const stopRecorder = async (): Promise<Blob | null> => {
    const rec = recorderRef.current;
    if (!rec || rec.state === "inactive") {
      recorderRef.current = null;
      stopCompositePipeline();
      return null;
    }
    return new Promise((resolve) => {
      rec.onstop = () => {
        const blob =
          chunksRef.current.length > 0
            ? new Blob(chunksRef.current, { type: rec.mimeType || "video/webm" })
            : null;
        chunksRef.current = [];
        recorderRef.current = null;
        stopCompositePipeline();
        resolve(blob);
      };
      try {
        rec.stop();
      } catch {
        recorderRef.current = null;
        stopCompositePipeline();
        resolve(null);
      }
    });
  };

  const stopMicMeter = () => {
    if (micRafRef.current) {
      cancelAnimationFrame(micRafRef.current);
      micRafRef.current = 0;
    }
    analyserRef.current = null;
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => undefined);
      audioCtxRef.current = null;
    }
    micSmoothRef.current = 0;
    speakingRef.current = false;
    for (const btn of [micBtnRef.current, pipMicBtnRef.current]) {
      if (!btn) continue;
      btn.style.setProperty("--mic-level", "0");
      btn.style.setProperty("--mic-lift", "0px");
      btn.classList.remove("is-speaking");
    }
  };

  const stopTrackSafe = (track: MediaStreamTrack | null | undefined) => {
    if (!track) return;
    try {
      track.stop();
    } catch {
      /* ignore */
    }
  };

  /** 释放本机全部音视频/共享轨，去掉标签页红点与地址栏摄像头图标 */
  const releaseLocalMedia = () => {
    stopMicMeter();
    if (shareComposeRafRef.current) {
      cancelAnimationFrame(shareComposeRafRef.current);
      shareComposeRafRef.current = 0;
    }
    try {
      shareComposeVideoRef.current?.pause();
    } catch {
      /* ignore */
    }
    if (shareComposeVideoRef.current) shareComposeVideoRef.current.srcObject = null;
    shareComposeVideoRef.current = null;
    shareComposeCanvasRef.current = null;

    // 共享时摄像头可能已从 localStream 拆出，必须单独 stop
    stopTrackSafe(cameraTrackRef.current);
    cameraTrackRef.current = null;
    stopTrackSafe(screenTrackRef.current);
    screenTrackRef.current = null;
    stopTrackSafe(screenRawTrackRef.current);
    screenRawTrackRef.current = null;

    localStreamRef.current?.getTracks().forEach((t) => stopTrackSafe(t));
    localStreamRef.current = null;

    for (const pc of pcsRef.current.values()) {
      try {
        for (const sender of pc.getSenders()) {
          stopTrackSafe(sender.track);
          try {
            void sender.replaceTrack(null);
          } catch {
            /* ignore */
          }
        }
      } catch {
        /* ignore */
      }
    }

    for (const el of [localVideoRef.current, miniVideoRef.current, camPipRef.current]) {
      if (!el) continue;
      try {
        el.pause();
      } catch {
        /* ignore */
      }
      el.srcObject = null;
    }

    sharingRef.current = false;
    sharingStateRef.current = false;
    camOnRef.current = false;
    micOnRef.current = false;
    setSharing(false);
    setCamOn(false);
    setMicOn(false);
  };

  const stopHeartbeat = () => {
    if (heartbeatTimerRef.current) {
      window.clearInterval(heartbeatTimerRef.current);
      heartbeatTimerRef.current = 0;
    }
  };

  const startHeartbeat = (ws: WebSocket) => {
    stopHeartbeat();
    heartbeatTimerRef.current = window.setInterval(() => {
      if (ws.readyState !== WebSocket.OPEN) return;
      try {
        ws.send(JSON.stringify({ type: "ping" }));
      } catch {
        /* ignore */
      }
    }, 20000);
  };

  const clearReconnectTimer = () => {
    if (reconnectTimerRef.current) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = 0;
    }
  };

  const cleanupMeeting = () => {
    stopHeartbeat();
    clearReconnectTimer();
    stopCompositePipeline();
    releaseLocalMedia();
    const sock = wsRef.current;
    wsRef.current = null;
    try {
      sock?.close();
    } catch {
      /* ignore */
    }
    pcsRef.current.forEach((pc) => {
      try {
        pc.close();
      } catch {
        /* ignore */
      }
    });
    pcsRef.current.clear();
    pendingIceRef.current.clear();
    makingOfferRef.current.clear();
    politePeersRef.current.clear();
    remoteAudiosRef.current.forEach((a) => {
      try {
        a.pause();
        a.srcObject = null;
      } catch {
        /* ignore */
      }
    });
    remoteAudiosRef.current.clear();
    remoteVideosRef.current.clear();
    peerIdRef.current = "";
    hostPeerIdRef.current = "";
    preferredPeerIdRef.current = "";
    remoteEndedRef.current = false;
    reconnectAttemptRef.current = 0;
    setHostPeerId("");
    setLocalPeerId("");
    setFocusPeerId(null);
    setEmojiOpen(false);
    setMinimized(false);
    setRailOpen(true);
    setPipPos(null);
    setReactions([]);
    setSidePanel(null);
    setChatMessages([]);
    setChatInput("");
    setChatUnread(0);
    setChatTarget(null);
    setMinutesText("");
    setMinutesLoading(false);
    setMinutesSource("");
    // 停掉纪要全局监听，但保留 summaryText/summaryOpen 供结束弹窗展示
    if (minutesTimerRef.current) {
      window.clearInterval(minutesTimerRef.current);
      minutesTimerRef.current = null;
    }
    minutesOnRef.current = false;
    setMinutesOn(false);
    setMinutesNextAt(null);
    minutesSegmentsRef.current = [];
    setMinutesSegments([]);
    speechLogRef.current = [];
    setRemotes([]);
    setActiveSpeaker(null);
    speakerLastIdRef.current = "";
    speakerHoldUntilRef.current = 0;
    speakingRef.current = false;
    micSmoothRef.current = 0;
    setStatus("已离开");
    setCreateFx(false);
    joinedAtRef.current = null;
    setElapsed(0);
    activeRef.current = null;
    setMeetingSessionActive(false);
    setMediaEpoch(0);
  };

  /**
   * 共享时本地绝不回显屏幕轨。
   * 若回显，而共享源又包含本会议窗，预览会一层套一层（你截图里的「很多层」）。
   * 对方仍正常收到真实屏幕；本地只保留提示 + 右下角小头像。
   */
  const syncLocalPreview = async () => {
    const cam = cameraTrackRef.current;

    const bindTrack = async (el: HTMLVideoElement | null, track: MediaStreamTrack | null) => {
      if (!el) return;
      if (!track || track.readyState !== "live") {
        el.srcObject = null;
        return;
      }
      const cur = el.srcObject;
      const same = cur instanceof MediaStream && cur.getVideoTracks()[0] === track;
      if (!same) el.srcObject = new MediaStream([track]);
      await el.play().catch(() => undefined);
    };

    const bindStream = async (el: HTMLVideoElement | null, stream: MediaStream | null) => {
      if (!el) return;
      if (!stream) {
        el.srcObject = null;
        return;
      }
      if (el.srcObject !== stream) el.srcObject = stream;
      await el.play().catch(() => undefined);
    };

    if (sharingRef.current) {
      await bindTrack(localVideoRef.current, null);
      await bindTrack(
        miniVideoRef.current,
        cam && cam.enabled && cam.readyState === "live" ? cam : null
      );
      await bindTrack(
        camPipRef.current,
        cam && cam.enabled && cam.readyState === "live" ? cam : null
      );
    } else {
      await bindStream(localVideoRef.current, localStreamRef.current);
      await bindStream(miniVideoRef.current, localStreamRef.current);
      await bindTrack(camPipRef.current, null);
    }
  };

  const playRemoteMedia = (peerId: string, stream: MediaStream) => {
    const videoEl = remoteVideosRef.current.get(peerId);
    if (videoEl) {
      if (videoEl.srcObject !== stream) videoEl.srcObject = stream;
      // 必须静音才能在无用户手势的 ontrack 回调里成功 play，否则整段黑屏
      videoEl.muted = true;
      videoEl.playsInline = true;
      void videoEl.play().catch(() => undefined);
    }
    const hasAudio = stream.getAudioTracks().some((t) => t.readyState !== "ended");
    if (!hasAudio) return;
    let audioEl = remoteAudiosRef.current.get(peerId);
    if (!audioEl) {
      audioEl = new Audio();
      audioEl.autoplay = true;
      remoteAudiosRef.current.set(peerId, audioEl);
    }
    if (audioEl.srcObject !== stream) audioEl.srcObject = stream;
    audioEl.muted = false;
    void audioEl.play().catch(() => undefined);
  };

  /** 写入/更新刷新恢复状态；仅在真正入会（拿到 peer_id）后有内容 */
  const persistResume = (patch?: Partial<Pick<MeetingResume, "peerId" | "camOn" | "micOn" | "joinedAt">>) => {
    const room = activeRef.current;
    const pid = patch?.peerId || peerIdRef.current;
    if (!room || !pid) return;
    const prev = readMeetingResume();
    writeMeetingResume({
      room,
      peerId: pid,
      displayName,
      camOn: patch?.camOn ?? camOnRef.current,
      micOn: patch?.micOn ?? micOnRef.current,
      joinedAt: patch?.joinedAt ?? prev?.joinedAt ?? joinedAtRef.current ?? Date.now(),
      savedAt: Date.now(),
      // 纪要字段：当前 ref 为空时保留上一次落盘值，避免刷新恢复竞态中被 welcome 清空
      minutesOn: minutesOnRef.current || Boolean(prev?.minutesOn),
      minutesSegments: minutesSegmentsRef.current.length
        ? minutesSegmentsRef.current
        : prev?.minutesSegments || [],
      speechLog: speechLogRef.current.length ? speechLogRef.current : prev?.speechLog || [],
      chatMessages: chatMessagesRef.current.length
        ? chatMessagesRef.current
        : prev?.chatMessages || []
    });
  };

  const publishMediaState = (
    next?: { camOn?: boolean; micOn?: boolean; sharing?: boolean },
    opts?: { control?: boolean }
  ) => {
    if (next?.camOn !== undefined) camOnRef.current = next.camOn;
    if (next?.micOn !== undefined) micOnRef.current = next.micOn;
    if (next?.sharing !== undefined) sharingStateRef.current = next.sharing;
    persistResume();
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
    wsRef.current.send(
      JSON.stringify({
        type: "media-state",
        cam_on: camOnRef.current,
        mic_on: micOnRef.current,
        sharing: sharingStateRef.current,
        // control=true：用户主动开关摄像头，其他端需联动本机设备；
        // 跟随动作与状态告知为 false，避免多端来回回弹。
        control: Boolean(opts?.control)
      })
    );
  };

  const flushPendingIce = async (remoteId: string, pc: RTCPeerConnection) => {
    const queued = pendingIceRef.current.get(remoteId) || [];
    if (!queued.length) return;
    pendingIceRef.current.set(remoteId, []);
    for (const candidate of queued) {
      try {
        await pc.addIceCandidate(candidate);
      } catch {
        /* ignore stale candidates */
      }
    }
  };

  const sendOffer = async (remoteId: string, pc: RTCPeerConnection) => {
    if (makingOfferRef.current.get(remoteId)) return;
    if (pc.signalingState !== "stable") return;
    makingOfferRef.current.set(remoteId, true);
    try {
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            type: "offer",
            to: remoteId,
            sdp: { type: pc.localDescription?.type, sdp: pc.localDescription?.sdp }
          })
        );
      }
    } catch {
      /* ignore */
    } finally {
      makingOfferRef.current.set(remoteId, false);
    }
  };

  const attachRemoteStream = (remoteId: string, incoming: MediaStream, track?: MediaStreamTrack) => {
    let bound = incoming;
    setRemotes((prev) => {
      const exists = prev.find((p) => p.peerId === remoteId);
      if (exists?.stream) {
        if (track && !exists.stream.getTracks().includes(track)) {
          try {
            exists.stream.addTrack(track);
          } catch {
            /* ignore */
          }
        }
        bound = exists.stream;
        return prev.map((p) => (p.peerId === remoteId ? { ...p, stream: exists.stream } : p));
      }
      if (track && !incoming.getTracks().includes(track)) {
        try {
          incoming.addTrack(track);
        } catch {
          /* ignore */
        }
      }
      bound = incoming;
      if (exists) return prev.map((p) => (p.peerId === remoteId ? { ...p, stream: incoming } : p));
      return [...prev, { peerId: remoteId, displayName: "参会者", stream: incoming }];
    });
    requestAnimationFrame(() => playRemoteMedia(remoteId, bound));
  };

  /**
   * polite=true：后入会者，主动发 offer，冲突时回退
   * 先挂 handler 再 addTrack；无本地视频时加 recvonly，保证能收到对方画面
   */
  const ensurePc = (remoteId: string, polite: boolean) => {
    let pc = pcsRef.current.get(remoteId);
    if (pc) return pc;

    politePeersRef.current.set(remoteId, polite);
    pc = new RTCPeerConnection({
      iceServers: resolveIceServers(activeRef.current, prefIce),
      iceCandidatePoolSize: 4
    });
    pcsRef.current.set(remoteId, pc);
    if (!pendingIceRef.current.has(remoteId)) pendingIceRef.current.set(remoteId, []);

    pc.onicecandidate = (ev) => {
      if (!ev.candidate || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
      wsRef.current.send(
        JSON.stringify({ type: "ice", to: remoteId, candidate: ev.candidate.toJSON() })
      );
    };

    pc.ontrack = (ev) => {
      const stream = ev.streams[0] ?? new MediaStream([ev.track]);
      attachRemoteStream(remoteId, stream, ev.track);
      ev.track.onunmute = () => playRemoteMedia(remoteId, stream);
      if (ev.track.kind === "video") {
        ev.track.onended = () => {
          setRemotes((prev) => [...prev]);
        };
      }
    };

    pc.onconnectionstatechange = () => {
      const state = pc!.connectionState;
      if (state === "connected") {
        window.setTimeout(() => {
          const el = remoteVideosRef.current.get(remoteId);
          const stream = el?.srcObject;
          if (stream instanceof MediaStream) playRemoteMedia(remoteId, stream);
        }, 300);
      }
      if (state === "failed") {
        try {
          pc!.restartIce();
        } catch {
          /* ignore */
        }
        if (politePeersRef.current.get(remoteId)) {
          void sendOffer(remoteId, pc!);
        }
      }
    };

    pc.onnegotiationneeded = () => {
      if (!politePeersRef.current.get(remoteId)) return;
      void sendOffer(remoteId, pc!);
    };

    const local = localStreamRef.current;
    const sendKinds = new Set<string>();
    if (local) {
      for (const track of local.getTracks()) {
        sendKinds.add(track.kind);
        pc.addTrack(track, local);
      }
    }
    if (!sendKinds.has("audio")) {
      pc.addTransceiver("audio", { direction: "recvonly" });
    }
    if (!sendKinds.has("video")) {
      pc.addTransceiver("video", { direction: "recvonly" });
    }

    if (polite) {
      void sendOffer(remoteId, pc);
    } else {
      window.setTimeout(() => {
        const existing = pcsRef.current.get(remoteId);
        if (!existing) return;
        if (existing.remoteDescription || existing.signalingState !== "stable") return;
        void sendOffer(remoteId, existing);
      }, 2000);
    }
    return pc;
  };

  /** 非主持人入会前询问是否打开摄像头/麦克风 */
  const promptJoinMedia = () =>
    new Promise<{ audio: boolean; video: boolean } | null>((resolve) => {
      Modal.confirm({
        title: "是否打开摄像头和麦克风？",
        icon: <VideoCameraOutlined />,
        content: "加入会议前请选择设备。关闭后也可在会议内随时开启。",
        okText: "打开摄像头和麦克风",
        cancelText: "仅打开麦克风",
        centered: true,
        onOk: () => resolve({ audio: true, video: true }),
        onCancel: () => resolve({ audio: true, video: false })
      });
    });

  const acquireMedia = async (pref: { audio: boolean; video: boolean }) => {
    if (!pref.audio && !pref.video) {
      return new MediaStream();
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      const host = window.location.hostname;
      const insecureLan =
        window.location.protocol === "http:" && host !== "localhost" && host !== "127.0.0.1";
      throw new Error(
        insecureLan
          ? "当前是 http 局域网地址，浏览器禁止摄像头/麦克风。请用 https://你的IP:5173 打开（首次需点「继续访问」）"
          : "浏览器不支持媒体设备，请换用 Chrome/Edge 并允许摄像头麦克风"
      );
    }
    try {
      return await Promise.race([
        navigator.mediaDevices.getUserMedia({
          audio: pref.audio,
          video: pref.video
            ? { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } }
            : false
        }),
        new Promise<MediaStream>((_, reject) => {
          window.setTimeout(() => reject(new Error("获取设备超时，请检查浏览器权限")), 25000);
        })
      ]);
    } catch (firstErr) {
      if (pref.video && pref.audio) {
        try {
          const audioOnly = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
          message.warning("未能开启摄像头，已以语音模式入会");
          return audioOnly;
        } catch {
          throw firstErr;
        }
      }
      throw firstErr;
    }
  };

  const startInPageMeeting = async (room: VideoRoom, opts?: StartMeetingOpts) => {
    const joinable = room.joinable ?? isMeetingJoinable(room.start_at, room.end_at);
    if (!joinable) {
      setCreateFx(false);
      message.warning(room.join_hint || meetingJoinHint(room.start_at, room.end_at));
      return;
    }
    if (!canJoinMeeting) {
      setCreateFx(false);
      message.warning("当前身份无权加入会议");
      return;
    }

    let mediaPref = opts?.mediaPref || { audio: true, video: true };
    if (opts?.askMedia && !opts?.mediaPref) {
      setCreateFx(false);
      const picked = await promptJoinMedia();
      if (!picked) return;
      mediaPref = picked;
    }

    const resumePeerId = opts?.resumePeerId || "";
    await stopRecorder();
    intentionalCloseRef.current = false;
    reconnectAttemptRef.current = 0;
    preferredPeerIdRef.current = "";
    cleanupMeeting();
    // cleanupMeeting 会清空 preferredPeerIdRef，恢复时在其后写回原 peer_id
    if (resumePeerId) preferredPeerIdRef.current = resumePeerId;
    setCreateFx(true);
    setCreateFxText(resumePeerId ? "正在恢复会议" : "办公会议室正在加入");
    setActive(room);
    activeRef.current = room;
    setMeetingSessionActive(true);
    setMinimized(false);
    setStatus("办公会议室正在创建");
    joinedAtRef.current = opts?.startedAt || Date.now();
    setElapsed(
      Math.max(0, Math.floor((Date.now() - joinedAtRef.current) / 1000))
    );

    try {
      setStatus(
        mediaPref.video
          ? "正在获取摄像头 / 麦克风…"
          : mediaPref.audio
            ? "正在获取麦克风…"
            : "正在进入会议室…"
      );
      const stream = await acquireMedia(mediaPref);
      localStreamRef.current = stream;
      cameraTrackRef.current = stream.getVideoTracks()[0] || null;
      screenTrackRef.current = null;
      setSharing(false);
      setMicOn(Boolean(stream.getAudioTracks().some((t) => t.enabled)));
      setCamOn(Boolean(stream.getVideoTracks()[0]));
      micOnRef.current = Boolean(stream.getAudioTracks().some((t) => t.enabled));
      camOnRef.current = Boolean(stream.getVideoTracks()[0]);
      setMediaEpoch((n) => n + 1);
      if (localVideoRef.current) {
        localVideoRef.current.srcObject = stream;
        await localVideoRef.current.play().catch(() => undefined);
      }

      // 合成录制：本地 + 远端画面/声音，回放可看到所有人
      startCompositeRecorder(stream);

      setStatus("正在连接会议室…");
      const auth = await ensureOwnerAuth();
      const url = signalUrl(room.room_name, auth.ownerId, auth.ticket, displayName, role, preferredPeerIdRef.current || undefined);

      const clearBoot = () => setCreateFx(false);
      const failBoot = (tip: string) => {
        setStatus(tip);
        clearBoot();
        message.error(tip);
      };

      const scheduleSignalReconnect = () => {
        if (intentionalCloseRef.current || !activeRef.current) return;
        if (reconnectAttemptRef.current >= 8) {
          message.warning("会议连接已断开");
          void leaveFnRef.current({ remoteEnded: true });
          return;
        }
        reconnectAttemptRef.current += 1;
        setStatus(`信令重连中（${reconnectAttemptRef.current}）…`);
        clearReconnectTimer();
        const delay = Math.min(10000, 600 + reconnectAttemptRef.current * 500);
        reconnectTimerRef.current = window.setTimeout(() => {
          void (async () => {
            const roomNow = activeRef.current;
            if (!roomNow || intentionalCloseRef.current) return;
            try {
              const nextAuth = await ensureOwnerAuth();
              const nextUrl = signalUrl(
                roomNow.room_name,
                nextAuth.ownerId,
                nextAuth.ticket,
                displayName,
                role,
                preferredPeerIdRef.current || undefined
              );
              const nextWs = new WebSocket(nextUrl);
              wsRef.current = nextWs;
              attachSignalLifecycle(nextWs, { isReconnect: true });
              nextWs.onmessage = signalMessageHandler;
            } catch {
              scheduleSignalReconnect();
            }
          })();
        }, delay);
      };

      const markSignalReady = (socket: WebSocket, isReconnect: boolean) => {
        startHeartbeat(socket);
        reconnectAttemptRef.current = 0;
        if (isReconnect) {
          setStatus("会议进行中 · 信令已恢复");
          message.success("会议连接已恢复");
        } else {
          setStatus("会议进行中 · 正在录制");
          clearBoot();
        }
      };

      const attachSignalLifecycle = (socket: WebSocket, opts?: { isReconnect?: boolean }) => {
        const isReconnect = Boolean(opts?.isReconnect);
        const bootTimer = window.setTimeout(() => {
          if (socket.readyState === WebSocket.OPEN) return;
          try {
            socket.close();
          } catch {
            /* ignore */
          }
          if (!isReconnect) {
            failBoot("连接会议室超时，请确认后端已启动后重试");
            intentionalCloseRef.current = true;
            cleanupMeeting();
            setActive(null);
          }
        }, isReconnect ? 8000 : 12000);

        socket.onopen = () => {
          window.clearTimeout(bootTimer);
          markSignalReady(socket, isReconnect);
        };
        socket.onerror = () => {
          window.clearTimeout(bootTimer);
          if (!isReconnect && socket.readyState !== WebSocket.OPEN) {
            failBoot("视频信令连接失败，请确认后端已启动");
            intentionalCloseRef.current = true;
            cleanupMeeting();
            setActive(null);
          }
        };
        socket.onclose = (ev) => {
          window.clearTimeout(bootTimer);
          stopHeartbeat();
          if (wsRef.current === socket) wsRef.current = null;
          if (intentionalCloseRef.current || !activeRef.current) return;
          if (ev.code === 4000) {
            if (!remoteEndedRef.current) {
              remoteEndedRef.current = true;
              message.info("会议已结束");
              void leaveFnRef.current({ remoteEnded: true });
            }
            return;
          }
          scheduleSignalReconnect();
        };
      };

      const signalMessageHandler = async (ev: MessageEvent) => {
        const ws = wsRef.current;
        if (!ws) return;
        let msg: Record<string, unknown>;
        try {
          msg = JSON.parse(String(ev.data));
        } catch {
          return;
        }
        const type = String(msg.type || "");
        if (type === "pong") return;
        if (type === "welcome") {
          // welcome 到达即视为入会成功，避免 onopen 竞态导致启动层卡死
          clearBoot();
          peerIdRef.current = String(msg.peer_id || "");
          preferredPeerIdRef.current = peerIdRef.current;
          setLocalPeerId(peerIdRef.current);
          const hostId = String(msg.host_peer_id || "");
          hostPeerIdRef.current = hostId;
          setHostPeerId(hostId);
          const peers =
            (msg.peers as Array<{
              peer_id: string;
              display_name?: string;
              is_host?: boolean;
              cam_on?: boolean;
              mic_on?: boolean;
              sharing?: boolean;
            }>) || [];
          setStatus(peers.length ? `会议进行中 · ${peers.length + 1} 人` : "会议进行中");
          for (const p of peers) {
            setRemotes((prev) =>
              prev.some((x) => x.peerId === p.peer_id)
                ? prev
                : [
                    ...prev,
                    {
                      peerId: p.peer_id,
                      displayName: p.display_name || "参会者",
                      isHost: Boolean(p.is_host) || p.peer_id === hostId,
                      camOn: p.cam_on !== false,
                      micOn: p.mic_on !== false,
                      sharing: Boolean(p.sharing)
                    }
                  ]
            );
            const existingPc = pcsRef.current.get(p.peer_id);
            ensurePc(p.peer_id, true);
            if (msg.reclaimed && existingPc) {
              try {
                existingPc.restartIce();
              } catch {
                /* ignore */
              }
            }
          }
          // 入会成功后即落盘，刷新页面可自动恢复（含原 peer_id，服务端会回收席位）
          persistResume({ peerId: peerIdRef.current });
          publishMediaState();
          return;
        }
        if (type === "peer-joined") {
          const pid = String(msg.peer_id || "");
          if (!pid || pid === peerIdRef.current) return;
          setRemotes((prev) => {
            if (prev.some((x) => x.peerId === pid)) return prev;
            const next = [
              ...prev,
              {
                peerId: pid,
                displayName: String(msg.display_name || "参会者"),
                isHost: Boolean(msg.is_host),
                camOn: msg.cam_on !== false,
                micOn: msg.mic_on !== false,
                sharing: Boolean(msg.sharing)
              }
            ];
            setStatus(`会议进行中 · ${next.length + 1} 人`);
            return next;
          });
          ensurePc(pid, false);
          // 告知新人当前本端设备状态
          publishMediaState();
          return;
        }
        if (type === "media-state") {
          const from = String(msg.from || "");
          if (!from || from === peerIdRef.current) return;
          setRemotes((prev) =>
            prev.map((p) =>
              p.peerId === from
                ? {
                    ...p,
                    camOn: msg.cam_on !== false,
                    micOn: msg.mic_on !== false,
                    sharing: Boolean(msg.sharing)
                  }
                : p
            )
          );
          // 设备联动：仅「用户主动开关摄像头」(control) 才驱动本机跟随；
          // 跟随回执与状态告知 control=false，避免多端来回回弹。
          if (msg.control === true && typeof msg.cam_on === "boolean") {
            void applyCamSync(Boolean(msg.cam_on));
          }
          return;
        }
        if (type === "meeting-ended") {
          if (remoteEndedRef.current) return;
          remoteEndedRef.current = true;
          intentionalCloseRef.current = true;
          message.info("主持人已结束会议");
          void leaveFnRef.current({ remoteEnded: true });
          return;
        }
        if (type === "peer-left") {
          const pid = String(msg.peer_id || "");
          pcsRef.current.get(pid)?.close();
          pcsRef.current.delete(pid);
          pendingIceRef.current.delete(pid);
          makingOfferRef.current.delete(pid);
          politePeersRef.current.delete(pid);
          const audioEl = remoteAudiosRef.current.get(pid);
          if (audioEl) {
            try {
              audioEl.pause();
              audioEl.srcObject = null;
            } catch {
              /* ignore */
            }
            remoteAudiosRef.current.delete(pid);
          }
          remoteVideosRef.current.delete(pid);
          setRemotes((prev) => {
            const next = prev.filter((p) => p.peerId !== pid);
            setStatus(next.length ? `会议进行中 · ${next.length + 1} 人` : "会议进行中");
            return next;
          });
          return;
        }
        if (type === "host-changed") {
          const hostId = String(msg.host_peer_id || "");
          hostPeerIdRef.current = hostId;
          setHostPeerId(hostId);
          setRemotes((prev) => prev.map((p) => ({ ...p, isHost: p.peerId === hostId })));
          if (hostId === peerIdRef.current) {
            message.success("你已成为主持人");
          } else if (String(msg.reason || "") === "transfer") {
            const name =
              remotesRef.current.find((p) => p.peerId === hostId)?.displayName || "参会者";
            message.info(`主持人已转交给 ${name}`);
          }
          return;
        }
        if (type === "reaction") {
          const emoji = String(msg.emoji || "");
          if (!emoji) return;
          const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
          const fromName =
            String(msg.from || "") === peerIdRef.current
              ? displayName || "我"
              : String(msg.display_name || "参会者");
          setReactions((prev) => [
            ...prev.slice(-12),
            { id, emoji, fromName, x: 18 + Math.random() * 64 }
          ]);
          window.setTimeout(() => {
            setReactions((prev) => prev.filter((r) => r.id !== id));
          }, 2600);
          return;
        }
        if (type === "chat") {
          const text = String(msg.text || "").trim();
          if (!text) return;
          const from = String(msg.from || "");
          const to = String(msg.to || "");
          const scope: ChatMessage["scope"] = String(msg.scope || "") === "private" || Boolean(to) ? "private" : "room";
          const self = Boolean(from) && from === peerIdRef.current;
          const fromName = self
            ? displayName || "我"
            : String(msg.display_name || "参会者");
          const roleTag = String(msg.role_label || "").trim() || "成员";
          const peerWith =
            scope === "private"
              ? self
                ? to
                : from
              : undefined;
          const id = `${String(msg.ts || Date.now())}-${from || "anon"}-${to || "room"}-${Math.random()
            .toString(36)
            .slice(2, 6)}`;
          setChatMessages((prev) => {
            if (
              prev.some(
                (m) =>
                  m.id === id ||
                  (self &&
                    m.self &&
                    m.text === text &&
                    m.scope === scope &&
                    (m.peerWith || "") === (peerWith || "") &&
                    Date.now() - m.ts < 1200)
              )
            ) {
              return prev;
            }
            return [
              ...prev,
              {
                id,
                peerId: from,
                fromName,
                roleLabel: roleTag,
                text,
                ts: Number(msg.ts) || Date.now(),
                self,
                scope,
                peerWith
              }
            ].slice(-300);
          });
          if (!self) {
            setSidePanel((panel) => {
              if (panel !== "chat") setChatUnread((n) => Math.min(99, n + 1));
              return panel;
            });
          }
          return;
        }
        if (type === "offer") {
          const from = String(msg.from || "");
          if (!from || !msg.sdp) return;
          const iAmPolite =
            Boolean(peerIdRef.current) &&
            Boolean(hostPeerIdRef.current) &&
            peerIdRef.current !== hostPeerIdRef.current;
          const pc = pcsRef.current.get(from) || ensurePc(from, iAmPolite);
          const polite = politePeersRef.current.get(from) ?? iAmPolite;
          try {
            const sdp = msg.sdp as RTCSessionDescriptionInit;
            const collision =
              makingOfferRef.current.get(from) === true || pc.signalingState !== "stable";
            if (collision) {
              if (!polite) {
                // 非礼貌方在冲突时忽略对方 offer，等待对方回答本端 offer
                return;
              }
              try {
                await pc.setLocalDescription({ type: "rollback" } as RTCSessionDescriptionInit);
              } catch {
                /* ignore */
              }
            }
            await pc.setRemoteDescription(sdp);
            await flushPendingIce(from, pc);
            const answer = await pc.createAnswer();
            await pc.setLocalDescription(answer);
            if (ws.readyState === WebSocket.OPEN) {
              ws.send(
                JSON.stringify({
                  type: "answer",
                  to: from,
                  sdp: { type: pc.localDescription?.type, sdp: pc.localDescription?.sdp }
                })
              );
            }
          } catch {
            /* ignore bad SDP */
          }
          return;
        }
        if (type === "answer") {
          const from = String(msg.from || "");
          const pc = pcsRef.current.get(from);
          if (!pc || !msg.sdp) return;
          try {
            if (pc.signalingState !== "have-local-offer") return;
            await pc.setRemoteDescription(msg.sdp as RTCSessionDescriptionInit);
            await flushPendingIce(from, pc);
          } catch {
            /* ignore */
          }
          return;
        }
        if (type === "ice") {
          const from = String(msg.from || "");
          if (!from || !msg.candidate) return;
          const candidate = msg.candidate as RTCIceCandidateInit;
          const pc = pcsRef.current.get(from) || ensurePc(from, false);
          if (!pc.remoteDescription) {
            const q = pendingIceRef.current.get(from) || [];
            q.push(candidate);
            pendingIceRef.current.set(from, q);
            return;
          }
          try {
            await pc.addIceCandidate(candidate);
          } catch {
            /* ignore */
          }
        }
      };

      // 先定义完 handler 再建连，并立刻绑事件，避免 localhost 上 onopen 早于绑定导致启动层卡死
      const ws = new WebSocket(url);
      wsRef.current = ws;
      attachSignalLifecycle(ws);
      ws.onmessage = signalMessageHandler;
      if (ws.readyState === WebSocket.OPEN) {
        markSignalReady(ws, false);
      }
    } catch (err) {
      cleanupMeeting();
      setActive(null);
      setCreateFx(false);
      const name = err instanceof Error ? err.message : "无法打开媒体设备";
      message.error(/Permission|NotAllowed/i.test(name) ? "请允许浏览器使用摄像头和麦克风" : name);
    }
  };


  useEffect(() => {
    if (!active || !localStreamRef.current || !micOn || mediaEpoch < 1) {
      if (micRafRef.current) {
        cancelAnimationFrame(micRafRef.current);
        micRafRef.current = 0;
      }
      micSmoothRef.current = 0;
      speakingRef.current = false;
      for (const btn of [micBtnRef.current, pipMicBtnRef.current]) {
        if (!btn) continue;
        btn.style.setProperty("--mic-level", "0");
        btn.style.setProperty("--mic-lift", "0px");
        btn.classList.remove("is-speaking");
      }
      return;
    }
    const stream = localStreamRef.current;
    const audioTracks = stream.getAudioTracks().filter((t) => t.readyState === "live");
    if (!audioTracks.length) return;

    let cancelled = false;
    let source: MediaStreamAudioSourceNode | null = null;
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const ctx =
      audioCtxRef.current && audioCtxRef.current.state !== "closed"
        ? audioCtxRef.current
        : new AudioCtx();
    audioCtxRef.current = ctx;
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 256;
    analyser.smoothingTimeConstant = 0.85;
    analyserRef.current = analyser;
    const audioOnly = new MediaStream(audioTracks);
    try {
      source = ctx.createMediaStreamSource(audioOnly);
      source.connect(analyser);
    } catch {
      return;
    }
    const data = new Uint8Array(analyser.frequencyBinCount);
    let lastSpeakToggle = 0;

    const paintMic = (level: number, isSpeak: boolean) => {
      const lift = isSpeak ? Math.min(8, 1.5 + level * 7) : 0;
      for (const btn of [micBtnRef.current, pipMicBtnRef.current]) {
        if (!btn) continue;
        btn.style.setProperty("--mic-level", level.toFixed(3));
        btn.style.setProperty("--mic-lift", `${lift.toFixed(1)}px`);
        btn.classList.toggle("is-speaking", isSpeak);
      }
    };

    const tick = () => {
      if (cancelled) return;
      analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i += 1) {
        const v = (data[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / data.length);
      const raw = Math.min(1, Math.max(0, (rms - 0.018) / 0.2));
      // 强平滑，避免电平条乱蹦
      micSmoothRef.current = micSmoothRef.current * 0.88 + raw * 0.12;
      const smooth = micSmoothRef.current;
      paintMic(smooth, speakingRef.current);

      const now = performance.now();
      if (now - lastSpeakToggle > 180) {
        if (!speakingRef.current && smooth > 0.14) {
          speakingRef.current = true;
          paintMic(smooth, true);
          lastSpeakToggle = now;
        } else if (speakingRef.current && smooth < 0.06) {
          speakingRef.current = false;
          paintMic(smooth, false);
          lastSpeakToggle = now;
        }
      }
      micRafRef.current = requestAnimationFrame(tick);
    };

    void ctx.resume().then(() => {
      if (!cancelled) micRafRef.current = requestAnimationFrame(tick);
    });

    return () => {
      cancelled = true;
      if (micRafRef.current) {
        cancelAnimationFrame(micRafRef.current);
        micRafRef.current = 0;
      }
      try {
        source?.disconnect();
        analyser.disconnect();
      } catch {
        /* ignore */
      }
      analyserRef.current = null;
    };
  }, [active, micOn, mediaEpoch]);

  // 本地预览随共享/最小化切换
  useEffect(() => {
    sharingRef.current = sharing;
    void syncLocalPreview();
  }, [sharing, camOn, mediaEpoch, minimized]);

  useEffect(() => {
    if (!active || !localStreamRef.current) return;
    if (sharing) {
      void syncLocalPreview();
      return;
    }
    const stream = localStreamRef.current;
    const target = minimized ? miniVideoRef.current : localVideoRef.current;
    if (!target) return;
    if (target.srcObject !== stream) target.srcObject = stream;
    target.play().catch(() => undefined);
  }, [active, minimized, camOn, sharing, remotes.length, hostPeerId, localPeerId]);

  useEffect(() => {
    remotes.forEach((p) => {
      if (p.stream) playRemoteMedia(p.peerId, p.stream);
    });
  }, [remotes]);

  const instantMutation = useMutation({
    mutationFn: () =>
      createInstantVideo({
        title: instantTitle.trim() || "即时视频会议",
        duration_minutes: 60,
        create_calendar_event: true,
        account_email: accountEmail,
        display_name: displayName
      }),
    onMutate: () => {
      setCreateFx(true);
      setCreateFxText("办公会议室正在创建");
    },
    onSuccess: async (room) => {
      await queryClient.invalidateQueries({ queryKey: ["calendar"] });
      await startInPageMeeting({ ...room, joinable: true, join_hint: "进行中" });
    },
    onError: () => {
      setCreateFx(false);
      message.error("创建即时会议失败");
    }
  });

  useEffect(() => {
    if (!pendingJoinEventId && !pendingJoinCode) return;
    let cancelled = false;
    (async () => {
      setCreateFx(true);
      setCreateFxText(pendingJoinCode ? "办公会议室正在加入" : "办公会议室正在创建");
      try {
        const room = pendingJoinCode
          ? await fetchVideoRoomByCode(pendingJoinCode, { displayName })
          : await fetchVideoRoom(pendingJoinEventId!, { displayName });
        if (!cancelled) {
          await startInPageMeeting(
            pendingJoinCode ? { ...room, joinable: true, join_hint: "进行中" } : room,
            { askMedia: true }
          );
        }
      } catch {
        if (!cancelled) {
          setCreateFx(false);
          message.error(pendingJoinCode ? "会议号无效或会议不存在" : "无法进入该会议");
        }
      } finally {
        if (!cancelled) onPendingJoinConsumed?.();
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingJoinEventId, pendingJoinCode, displayName]);

  /**
   * 刷新页面不丢会议：挂载后若 sessionStorage 有未结束的会议，自动重连回去。
   * 沿用原 peer_id，服务端会回收席位；摄像头/麦克风按上次状态恢复并广播同步。
   */
  useEffect(() => {
    if (resumeAttemptedRef.current) return;
    if (!accountEmail || !canJoinMeeting) return;
    // 用户正在走「会议号/日程」主动入会，交给 pendingJoin 处理，避免双重入会
    if (pendingJoinEventId || pendingJoinCode) return;
    const saved = readMeetingResume();
    if (!saved) return;
    resumeAttemptedRef.current = true;
    (async () => {
      setCreateFx(true);
      setCreateFxText("正在恢复会议");
      try {
        await startInPageMeeting(
          { ...saved.room, joinable: true, join_hint: "进行中" },
          {
            resumePeerId: saved.peerId,
            mediaPref: { audio: saved.micOn !== false, video: saved.camOn !== false },
            startedAt: saved.joinedAt
          }
        );
        // 恢复纪要监听：startInPageMeeting 内部会清空纪要 state，需在其后写回
        if (saved.minutesSegments?.length) {
          minutesSegmentsRef.current = saved.minutesSegments;
          setMinutesSegments(saved.minutesSegments);
          setMinutesText(saved.minutesSegments[saved.minutesSegments.length - 1]?.markdown || "");
        }
        if (saved.speechLog?.length) speechLogRef.current = saved.speechLog;
        if (saved.chatMessages?.length) {
          chatMessagesRef.current = saved.chatMessages;
          setChatMessages(saved.chatMessages);
        }
        if (saved.minutesOn) {
          minutesOnRef.current = true;
          setMinutesOn(true);
          stopMinutesTimer();
          const next = Date.now() + MINUTES_INTERVAL_MS;
          setMinutesNextAt(next);
          minutesTimerRef.current = window.setInterval(() => {
            void (async () => {
              if (!minutesOnRef.current || !activeRef.current) {
                stopMinutesTimer();
                return;
              }
              await generateMinuteSegment({ silent: false });
              setMinutesNextAt(Date.now() + MINUTES_INTERVAL_MS);
              persistResume();
            })();
          }, MINUTES_INTERVAL_MS);
        }
        message.info("已恢复刷新前的会议");
      } catch {
        setCreateFx(false);
        clearMeetingResume();
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accountEmail, canJoinMeeting, pendingJoinEventId, pendingJoinCode, displayName]);

  const joinByCodeMutation = useMutation({
    mutationFn: (code: string) => fetchVideoRoomByCode(code, { displayName }),
    onMutate: () => {
      setCreateFx(true);
      setCreateFxText("办公会议室正在加入");
    },
    onSuccess: async (room) => {
      setJoinCodeInput("");
      await startInPageMeeting(
        { ...room, joinable: true, join_hint: room.join_hint || "进行中" },
        { askMedia: true }
      );
    },
    onError: (err: unknown) => {
      setCreateFx(false);
      const ax = err as { response?: { data?: { detail?: string } } };
      message.error(ax.response?.data?.detail || "会议号无效或会议不存在");
    }
  });

  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => {
      if (!joinedAtRef.current) return;
      setElapsed(Math.floor((Date.now() - joinedAtRef.current) / 1000));
    }, 1000);
    return () => window.clearInterval(id);
  }, [active]);

  // 纪要定时器回调为陈旧闭包：用 ref 镜像最新 state
  useEffect(() => {
    minutesOnRef.current = minutesOn;
  }, [minutesOn]);
  useEffect(() => {
    minutesSegmentsRef.current = minutesSegments;
  }, [minutesSegments]);
  useEffect(() => {
    chatMessagesRef.current = chatMessages;
  }, [chatMessages]);
  useEffect(() => {
    elapsedRef.current = elapsed;
  }, [elapsed]);
  useEffect(() => {
    displayNameRef.current = displayName;
  }, [displayName]);

  // 检测本端 + 远端谁在说话，顶部显示「XXX 正在发言」
  useEffect(() => {
    if (!active) {
      setActiveSpeaker(null);
      speakerLastIdRef.current = "";
      return;
    }

    let cancelled = false;
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const ctx = new AudioCtx();
    type Entry = {
      id: string;
      name: string;
      analyser: AnalyserNode;
      source: MediaStreamAudioSourceNode;
    };
    const entries: Entry[] = [];
    const data = new Uint8Array(256);

    const addStream = (
      id: string,
      name: string,
      stream: MediaStream | null | undefined,
      allow: boolean
    ) => {
      if (!allow || !stream || !id) return;
      const tracks = stream
        .getAudioTracks()
        .filter((t) => t.readyState === "live" && t.enabled !== false);
      if (!tracks.length) return;
      try {
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        analyser.smoothingTimeConstant = 0.82;
        const source = ctx.createMediaStreamSource(new MediaStream(tracks));
        source.connect(analyser);
        entries.push({ id, name: name || "参会者", analyser, source });
      } catch {
        /* ignore */
      }
    };

    addStream(
      localPeerId || "__local__",
      (displayName || "我").trim() || "我",
      localStreamRef.current,
      micOn
    );
    for (const p of remotesRef.current) {
      addStream(
        p.peerId,
        (p.displayName || "参会者").trim() || "参会者",
        p.stream,
        p.micOn !== false
      );
    }

    const levelOf = (analyser: AnalyserNode) => {
      analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i += 1) {
        const v = (data[i] - 128) / 128;
        sum += v * v;
      }
      return Math.sqrt(sum / data.length);
    };

    const tick = () => {
      if (cancelled) return;
      for (const p of remotesRef.current) {
        if (entries.some((e) => e.id === p.peerId)) continue;
        addStream(
          p.peerId,
          (p.displayName || "参会者").trim() || "参会者",
          p.stream,
          p.micOn !== false
        );
      }

      let best: { id: string; name: string; level: number } | null = null;
      for (const e of entries) {
        const level = levelOf(e.analyser);
        if (level > 0.032 && (!best || level > best.level)) {
          best = { id: e.id, name: e.name, level };
        }
      }

      const now = performance.now();
      if (best && best.level > 0.04) {
        speakerHoldUntilRef.current = now + 700;
        if (speakerLastIdRef.current !== best.id) {
          speakerLastIdRef.current = best.id;
          setActiveSpeaker({ id: best.id, name: best.name });
          // 全局监听：记录发言轨迹（同一人 3 秒内只记一次，避免抖动刷屏）
          if (minutesOnRef.current) {
            const last = speechLogRef.current[speechLogRef.current.length - 1];
            if (!last || last.name !== best.name || Date.now() - last.atMs > 3000) {
              speechLogRef.current = [
                ...speechLogRef.current.slice(-199),
                { name: best.name, atMs: Date.now() }
              ];
            }
          }
        }
      } else if (now > speakerHoldUntilRef.current && speakerLastIdRef.current) {
        speakerLastIdRef.current = "";
        setActiveSpeaker(null);
      }
      speakerRafRef.current = requestAnimationFrame(tick);
    };

    void ctx.resume().then(() => {
      if (!cancelled) speakerRafRef.current = requestAnimationFrame(tick);
    });

    return () => {
      cancelled = true;
      if (speakerRafRef.current) {
        cancelAnimationFrame(speakerRafRef.current);
        speakerRafRef.current = 0;
      }
      for (const e of entries) {
        try {
          e.source.disconnect();
          e.analyser.disconnect();
        } catch {
          /* ignore */
        }
      }
      void ctx.close().catch(() => undefined);
    };
  }, [
    active,
    micOn,
    mediaEpoch,
    displayName,
    localPeerId,
    remotes.map((p) => `${p.peerId}:${p.micOn}:${p.stream?.id || ""}`).join("|")
  ]);

  useEffect(() => () => {
    void stopRecorder();
    cleanupMeeting();
    if (playUrl) URL.revokeObjectURL(playUrl);
  }, []);

  const toggleMic = () => {
    const next = !micOn;
    localStreamRef.current?.getAudioTracks().forEach((t) => {
      t.enabled = next;
    });
    setMicOn(next);
    publishMediaState({ micOn: next });
  };

  const replaceOutgoingVideo = async (track: MediaStreamTrack | null) => {
    const stream = localStreamRef.current;
    if (!stream) return;
    const old = stream.getVideoTracks()[0];
    if (old && old !== track) stream.removeTrack(old);
    if (track && !stream.getVideoTracks().includes(track)) stream.addTrack(track);
    const needRenegotiate: string[] = [];
    for (const [peerId, pc] of pcsRef.current.entries()) {
      const videoSender =
        pc.getSenders().find((s) => s.track?.kind === "video") ||
        pc.getTransceivers().find((t) => t.receiver?.track?.kind === "video")?.sender;
      if (videoSender) {
        try {
          await videoSender.replaceTrack(track);
        } catch {
          if (track) {
            try {
              pc.addTrack(track, stream);
              needRenegotiate.push(peerId);
            } catch {
              /* ignore */
            }
          }
        }
      } else if (track) {
        pc.addTrack(track, stream);
        needRenegotiate.push(peerId);
      }
    }
    for (const peerId of needRenegotiate) {
      const pc = pcsRef.current.get(peerId);
      if (pc) void sendOffer(peerId, pc);
    }
    await syncLocalPreview();
  };

  const stopShareCompositor = (opts?: { stopRaw?: boolean }) => {
    if (shareComposeRafRef.current) {
      cancelAnimationFrame(shareComposeRafRef.current);
      shareComposeRafRef.current = 0;
    }
    const v = shareComposeVideoRef.current;
    if (v) {
      try {
        v.pause();
      } catch {
        /* ignore */
      }
      v.srcObject = null;
    }
    shareComposeVideoRef.current = null;
    shareComposeCanvasRef.current = null;
    if (opts?.stopRaw !== false) {
      try {
        screenRawTrackRef.current?.stop();
      } catch {
        /* ignore */
      }
      screenRawTrackRef.current = null;
    }
  };

  /**
   * 共享合成：先画真实画面，再只遮住本页会议浮层/小窗。
   * 不整帧涂黑（否则对端以为共享坏了）；遮住会议区即可打断套娃。
   */
  const startShareCompositor = async (rawTrack: MediaStreamTrack) => {
    stopShareCompositor({ stopRaw: false });
    try {
      screenRawTrackRef.current?.stop();
    } catch {
      /* ignore */
    }
    screenRawTrackRef.current = rawTrack;

    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.srcObject = new MediaStream([rawTrack]);
    shareComposeVideoRef.current = video;
    await video.play().catch(() => undefined);
    await new Promise<void>((resolve) => {
      if (video.videoWidth > 0) {
        resolve();
        return;
      }
      const timer = window.setTimeout(() => resolve(), 2500);
      video.addEventListener(
        "loadedmetadata",
        () => {
          window.clearTimeout(timer);
          resolve();
        },
        { once: true }
      );
    });

    const canvas = document.createElement("canvas");
    shareComposeCanvasRef.current = canvas;
    const ctx = canvas.getContext("2d", { alpha: false });
    if (!ctx) return rawTrack;

    const surface = String(
      (rawTrack.getSettings?.() as { displaySurface?: string } | undefined)?.displaySurface || ""
    );

    const paintMeetMask = (w: number, h: number) => {
      const vw = Math.max(1, window.innerWidth);
      const vh = Math.max(1, window.innerHeight);
      const ow = Math.max(1, window.outerWidth);
      const oh = Math.max(1, window.outerHeight);
      const aspectOk = Math.abs(w / h - vw / vh) < 0.18 || Math.abs(w / h - ow / oh) < 0.18;
      const sizeMatchViewport =
        aspectOk && Math.abs(w - vw) / Math.max(w, vw) < 0.35;
      const sizeMatchOuter =
        aspectOk && Math.abs(w - ow) / Math.max(w, ow) < 0.3;
      // 共享其它应用时不要乱涂；仅本页 Tab / 整屏 / 尺寸像本浏览器窗时遮会议区
      const shouldMask =
        surface === "browser" ||
        surface === "monitor" ||
        surface === "" ||
        sizeMatchViewport ||
        sizeMatchOuter;
      if (!shouldMask) return;

      const scaleX = w / vw;
      const scaleY = h / vh;
      const nodes = document.querySelectorAll(
        ".calendar-video-overlay, .meet-pip, .meet-create-fx"
      );
      nodes.forEach((node) => {
        const el = node as HTMLElement;
        const r = el.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) return;
        let x = r.left * scaleX;
        let y = r.top * scaleY;
        let rw = r.width * scaleX;
        let rh = r.height * scaleY;
        if (surface === "monitor") {
          const chromeY = Math.max(0, window.outerHeight - window.innerHeight);
          const sx = w / Math.max(1, window.screen.width);
          const sy = h / Math.max(1, window.screen.height);
          x = (window.screenX + r.left) * sx;
          y = (window.screenY + chromeY + r.top) * sy;
          rw = r.width * sx;
          rh = r.height * sy;
        }
        const pad = 10;
        ctx.fillStyle = "#0f172a";
        ctx.fillRect(x - pad, y - pad, rw + pad * 2, rh + pad * 2);
        ctx.fillStyle = "#cbd5e1";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        const fontMain = Math.max(14, Math.min(28, Math.floor(Math.min(rw, rh) / 12)));
        ctx.font = `700 ${fontMain}px system-ui,sans-serif`;
        ctx.fillText("会议画面已隐藏", x + rw / 2, y + rh / 2 - fontMain * 0.6);
        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.max(11, Math.floor(fontMain * 0.55))}px system-ui,sans-serif`;
        ctx.fillText("共享中", x + rw / 2, y + rh / 2 + fontMain * 0.7);
      });
    };

    const paint = () => {
      if (!sharingRef.current || !shareComposeVideoRef.current) return;
      const src = shareComposeVideoRef.current;
      const w = src.videoWidth;
      const h = src.videoHeight;
      if (w < 2 || h < 2) {
        shareComposeRafRef.current = requestAnimationFrame(paint);
        return;
      }
      if (canvas.width !== w) canvas.width = w;
      if (canvas.height !== h) canvas.height = h;
      ctx.drawImage(src, 0, 0, w, h);
      paintMeetMask(w, h);
      shareComposeRafRef.current = requestAnimationFrame(paint);
    };
    shareComposeRafRef.current = requestAnimationFrame(paint);

    // 先画几帧再输出，避免首帧黑屏
    await new Promise<void>((r) => window.setTimeout(r, 120));

    const outStream = canvas.captureStream(20);
    const outTrack = outStream.getVideoTracks()[0];
    if (!outTrack) return rawTrack;
    try {
      outTrack.contentHint = "detail";
    } catch {
      /* ignore */
    }
    return outTrack;
  };

  const stopScreenShare = async () => {
    const cam = cameraTrackRef.current;
    const outbound = screenTrackRef.current;
    stopShareCompositor({ stopRaw: true });
    try {
      outbound?.stop();
    } catch {
      /* ignore */
    }
    screenTrackRef.current = null;
    sharingRef.current = false;
    sharingStateRef.current = false;
    if (cam && cam.readyState === "live") {
      await replaceOutgoingVideo(cam);
      setCamOn(cam.enabled);
    } else {
      await replaceOutgoingVideo(null);
      setCamOn(false);
    }
    setSharing(false);
    publishMediaState({ sharing: false });
  };

  const toggleShare = async () => {
    if (!canShareScreen) {
      message.warning("当前身份无权共享屏幕");
      return;
    }
    if (sharing) {
      await stopScreenShare();
      message.info("已停止共享屏幕");
      return;
    }
    try {
      setPipPos(defaultPipPos());
      setMinimized(true);
      await new Promise<void>((r) => window.setTimeout(r, 200));

      let display: MediaStream | null = null;
      try {
        display = await navigator.mediaDevices.getDisplayMedia({
          video: {
            displaySurface: "window",
            frameRate: { ideal: 15, max: 24 }
          } as MediaTrackConstraints,
          audio: false,
          preferCurrentTab: false,
          selfBrowserSurface: "exclude",
          surfaceSwitching: "exclude",
          systemAudio: "exclude",
          monitorTypeSurfaces: "exclude"
        } as MediaStreamConstraints);
      } catch {
        try {
          display = await navigator.mediaDevices.getDisplayMedia({
            video: true,
            audio: false,
            preferCurrentTab: false,
            selfBrowserSurface: "exclude"
          } as MediaStreamConstraints);
        } catch {
          display = await navigator.mediaDevices.getDisplayMedia({
            video: true,
            audio: false
          });
        }
      }
      const rawTrack = display.getVideoTracks()[0];
      if (!rawTrack) {
        display.getTracks().forEach((t) => t.stop());
        message.error("未获取到屏幕画面");
        return;
      }
      const currentCam = localStreamRef.current?.getVideoTracks()[0];
      if (currentCam && currentCam !== rawTrack) {
        cameraTrackRef.current = currentCam;
      }
      if (cameraTrackRef.current && localStreamRef.current) {
        const inSend = localStreamRef.current.getVideoTracks().includes(cameraTrackRef.current);
        if (inSend) {
          localStreamRef.current.removeTrack(cameraTrackRef.current);
        }
      }

      sharingRef.current = true;
      sharingStateRef.current = true;
      setMinimized(true);
      // 直接发送原始屏幕轨：canvas+RAF 合成在切桌面/后台时会被浏览器节流导致“假死”
      stopShareCompositor({ stopRaw: false });
      screenRawTrackRef.current = rawTrack;
      screenTrackRef.current = rawTrack;
      try {
        rawTrack.contentHint = "detail";
      } catch {
        /* ignore */
      }
      rawTrack.onended = () => {
        void stopScreenShare();
      };

      await replaceOutgoingVideo(rawTrack);
      setSharing(true);
      setCamOn(Boolean(cameraTrackRef.current && cameraTrackRef.current.readyState === "live"));
      setEmojiOpen(false);
      setMinimized(true);
      publishMediaState({ sharing: true });
      message.success("已共享（请选其它窗口，勿选本会议页）");
    } catch (err) {
      stopShareCompositor({ stopRaw: true });
      sharingRef.current = false;
      sharingStateRef.current = false;
      const name = err instanceof Error ? err.message : "";
      if (/Permission|NotAllowed|denied/i.test(name)) {
        message.error("浏览器拒绝了屏幕共享，请允许权限后重试");
      } else {
        message.info("已取消屏幕共享");
      }
    }
  };

  /** 统一的摄像头开关实现。control=true 表示用户主动操作，会驱动其他端联动 */
  const setCameraEnabled = async (
    enabled: boolean,
    opts?: { control?: boolean; quiet?: boolean }
  ) => {
    if (!enabled) {
      // 真正 stop，否则标签页仍显示摄像头占用
      const cams = new Set<MediaStreamTrack>();
      if (cameraTrackRef.current) cams.add(cameraTrackRef.current);
      localStreamRef.current?.getVideoTracks().forEach((t) => cams.add(t));
      for (const t of cams) stopTrackSafe(t);
      cameraTrackRef.current = null;
      await replaceOutgoingVideo(null);
      setCamOn(false);
      camOnRef.current = false;
      publishMediaState({ camOn: false }, { control: opts?.control });
      await syncLocalPreview();
      return;
    }

    // 仅麦克风入会或上次已 stop，需要重新申请摄像头
    let cam =
      (cameraTrackRef.current && cameraTrackRef.current.readyState === "live"
        ? cameraTrackRef.current
        : null) ||
      localStreamRef.current?.getVideoTracks().find((t) => t.readyState === "live") ||
      null;

    if (!cam) {
      try {
        const media = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: false
        });
        cam = media.getVideoTracks()[0] || null;
        if (!cam) {
          media.getTracks().forEach((t) => t.stop());
          message.error("未获取到摄像头画面");
          return;
        }
        cameraTrackRef.current = cam;
        await replaceOutgoingVideo(cam);
        setCamOn(true);
        camOnRef.current = true;
        publishMediaState({ camOn: true }, { control: opts?.control });
        setMediaEpoch((n) => n + 1);
        if (!opts?.quiet) message.success("摄像头已开启");
      } catch (err) {
        const name = err instanceof Error ? err.message : "";
        if (opts?.quiet) {
          message.warning(
            /Permission|NotAllowed/i.test(name)
              ? "对方已开启摄像头，浏览器未授权自动打开，请手动点一次摄像头按钮"
              : "摄像头联动开启失败，请手动开启"
          );
        } else {
          message.error(
            /Permission|NotAllowed/i.test(name) ? "请允许浏览器使用摄像头" : "无法打开摄像头"
          );
        }
      }
      return;
    }

    cam.enabled = true;
    cameraTrackRef.current = cam;
    if (localStreamRef.current && !localStreamRef.current.getVideoTracks().includes(cam)) {
      await replaceOutgoingVideo(cam);
    } else {
      for (const pc of pcsRef.current.values()) {
        const sender = pc.getSenders().find((s) => s.track?.kind === "video");
        if (sender && sender.track !== cam) {
          try {
            await sender.replaceTrack(cam);
          } catch {
            /* ignore */
          }
        }
      }
      await syncLocalPreview();
    }
    setCamOn(true);
    camOnRef.current = true;
    publishMediaState({ camOn: true }, { control: opts?.control });
  };

  const toggleCam = async () => {
    if (sharing) {
      message.info("共享屏幕中，请先停止共享再开关摄像头");
      return;
    }
    // 用户主动操作：带 control，让其他浏览器联动开关本机摄像头
    await setCameraEnabled(!camOn, { control: true });
  };

  /** 收到远端「主动开关摄像头」时联动本机设备；本身不带 control，避免回弹 */
  const applyCamSync = async (enabled: boolean) => {
    if (sharing || sharingRef.current) return; // 共享屏幕时不抢占摄像头
    if (!activeRef.current) return;
    camSyncPendingRef.current = enabled;
    if (camSyncingRef.current) return;
    camSyncingRef.current = true;
    try {
      // 串行执行，连续开关时以最后一次目标为准
      while (camSyncPendingRef.current !== null) {
        const target = camSyncPendingRef.current;
        camSyncPendingRef.current = null;
        if (camOnRef.current !== target) {
          await setCameraEnabled(target, { control: false, quiet: true });
        }
      }
    } finally {
      camSyncingRef.current = false;
    }
  };

  /** 双击黄色会议号：复制纯数字会议号并弹提示 */
  const copyMeetingCode = async () => {
    if (!active) return;
    const code = meetingCodeOf(active);
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code);
      message.success(`会议号 ${formatMeetingCode(code)} 已复制`);
    } catch {
      message.error("复制失败，请手动复制");
    }
  };

  const copyLink = async () => {
    if (!active) return;
    const code = meetingCodeOf(active);
    const pretty = formatMeetingCode(code);
    const host = window.location.hostname;
    const usingLoopback = host === "localhost" || host === "127.0.0.1";
    // 在 localhost 开会时，邀请必须带局域网 IP，否则同事打开会连到他们自己的电脑
    const lanOrigin = String(
      (iceQuery.data as { lan_join_origin?: string } | undefined)?.lan_join_origin || ""
    ).replace(/\/$/, "");
    const shareOrigin = usingLoopback && lanOrigin ? lanOrigin : window.location.origin;
    const share = code
      ? `${shareOrigin}/calendar?code=${code}`
      : `${shareOrigin}/calendar?day=${day.format("YYYY-MM-DD")}`;
    const text = pretty
      ? `会议号：${pretty}\n请先打开：${shareOrigin}\n登录后点链接或输入会议号入会\n入会链接：${share}`
      : share;
    try {
      await navigator.clipboard.writeText(text);
      if (usingLoopback && !lanOrigin) {
        message.warning("已复制；请在 .env 设置 WEBRTC_TURN_EXTERNAL_IP 为本机局域网 IP 后重启后端");
      } else if (usingLoopback) {
        message.success(`已复制局域网邀请（${lanOrigin}），发给同 WiFi 同事`);
      } else {
        message.success(pretty ? `已复制会议号 ${pretty}` : "已复制入会链接");
      }
    } catch {
      message.error("复制失败");
    }
  };

  const sendReaction = (emoji: string) => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
    wsRef.current.send(JSON.stringify({ type: "reaction", emoji }));
  };

  const openSidePanel = (panel: MeetSidePanel) => {
    setSidePanel((cur) => (cur === panel ? null : panel));
    if (panel === "chat") setChatUnread(0);
    setEmojiOpen(false);
  };

  const startPrivateChat = (peerId: string, peerName?: string) => {
    if (!peerId || peerId === localPeerId) return;
    setChatTarget(peerId);
    setSidePanel("chat");
    setChatUnread(0);
    setEmojiOpen(false);
    message.info(`已切换与 ${peerName || "参会者"} 私聊`);
  };

  const visibleChatMessages = chatMessages.filter((m) => {
    if (!chatTarget) return m.scope === "room";
    return m.scope === "private" && m.peerWith === chatTarget;
  });

  const chatTargetName =
    remotes.find((p) => p.peerId === chatTarget)?.displayName || "参会者";

  const sendChatMessage = () => {
    const text = chatInput.trim().slice(0, 500);
    if (!text) return;
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      message.warning("信令未连接，稍后再发");
      return;
    }
    if (chatTarget && !remotes.some((p) => p.peerId === chatTarget)) {
      message.warning("对方已离开，已切回全员聊天");
      setChatTarget(null);
      return;
    }
    const payload: Record<string, string> = { type: "chat", text };
    if (chatTarget) payload.to = chatTarget;
    wsRef.current.send(JSON.stringify(payload));
    setChatInput("");
  };

  /** 生成一段阶段纪要并追加到 segments（手动/定时共用） */
  const generateMinuteSegment = async (opts?: { silent?: boolean }) => {
    const room = activeRef.current;
    if (!room) return;
    setMinutesLoading(true);
    try {
      const participants = [
        displayNameRef.current || "我",
        ...remotesRef.current.map((p) => p.displayName || "参会者")
      ];
      const chatLines = chatMessagesRef.current
        .filter((m) => m.scope === "room")
        .map((m) => `${m.fromName}：${m.text}`);
      // 全局监听：把发言轨迹并入纪要素材（同一人多次发言合并为一句话）
      const speechLines = speechLogRef.current.map((s) => {
        const at = s.atMs ? formatElapsed(Math.max(0, Math.floor((s.atMs - (joinedAtRef.current || s.atMs)) / 1000))) : "";
        return `${s.name}${at ? ` 在 ${at}` : ""} 发言`;
      });
      const data = await generateVideoMinutes({
        title: room.title || "即时视频会议",
        duration_seconds: elapsedRef.current,
        participants,
        chat_lines: [...chatLines, ...speechLines]
      });
      const seg: MinutesSegment = {
        index: minutesSegmentsRef.current.length + 1,
        atMs: Date.now(),
        markdown: data.markdown || "",
        source: data.source || ""
      };
      minutesSegmentsRef.current = [...minutesSegmentsRef.current, seg];
      setMinutesSegments(minutesSegmentsRef.current);
      setMinutesText(data.markdown || "");
      setMinutesSource(data.source || "");
      persistResume();
      if (!opts?.silent) {
        message.success(
          data.source === "zhipu" || data.source === "llm"
            ? `第 ${seg.index} 段 AI 纪要已生成`
            : `第 ${seg.index} 段纪要已生成（模板）`
        );
      }
    } catch (err) {
      const ax = err as { response?: { data?: { detail?: string } }; message?: string };
      if (!opts?.silent) {
        message.error(ax.response?.data?.detail || ax.message || "生成纪要失败");
      }
    } finally {
      setMinutesLoading(false);
    }
  };

  /** 停掉纪要定时器 */
  const stopMinutesTimer = () => {
    if (minutesTimerRef.current) {
      window.clearInterval(minutesTimerRef.current);
      minutesTimerRef.current = null;
    }
    setMinutesNextAt(null);
  };

  /** 关闭纪要全局监听 */
  const stopMinutesListening = () => {
    stopMinutesTimer();
    minutesOnRef.current = false;
    setMinutesOn(false);
    // 明确写 false：persistResume 对 minutesOn 做了「空则保留」的兜底
    const cur = readMeetingResume();
    if (cur) writeMeetingResume({ ...cur, minutesOn: false, savedAt: Date.now() });
  };

  /** 开启纪要全局监听：立即出第一段，之后每 5 分钟一段 */
  const startMinutesListening = async () => {
    if (!activeRef.current) return;
    if (minutesOnRef.current) {
      message.info("纪要监听已在进行中");
      return;
    }
    minutesOnRef.current = true;
    setMinutesOn(true);
    persistResume();
    message.success("已开启全局监听，每 5 分钟自动生成一段纪要，会议结束自动汇总");
    // 立即生成第一段
    await generateMinuteSegment({ silent: true });
    message.info("第 1 段纪要已生成");
    stopMinutesTimer();
    const next = Date.now() + MINUTES_INTERVAL_MS;
    setMinutesNextAt(next);
    minutesTimerRef.current = window.setInterval(() => {
      void (async () => {
        if (!minutesOnRef.current || !activeRef.current) {
          stopMinutesTimer();
          return;
        }
        await generateMinuteSegment({ silent: false });
        setMinutesNextAt(Date.now() + MINUTES_INTERVAL_MS);
        persistResume();
      })();
    }, MINUTES_INTERVAL_MS);
  };

  /** 手动点击「生成纪要」 */
  const runAiMinutes = async () => {
    if (minutesOnRef.current) {
      await generateMinuteSegment();
      return;
    }
    await startMinutesListening();
  };

  /** 会议结束：汇总所有阶段纪要成一个 Markdown，存历史 + 展示 */
  const finalizeMinutes = async () => {
    const segs = minutesSegmentsRef.current.slice();
    if (!segs.length) return;
    const room = activeRef.current;
    const totalSeconds = joinedAtRef.current
      ? Math.max(0, Math.floor((Date.now() - joinedAtRef.current) / 1000))
      : elapsedRef.current;
    const participants = [
      displayNameRef.current || "我",
      ...remotesRef.current.map((p) => p.displayName || "参会者")
    ];
    let aggregate = [
      `# ${room?.title || "视频会议"} · 会议纪要汇总`,
      "",
      `- 会议时长：${formatElapsed(totalSeconds)}`,
      `- 参会人员：${Array.from(new Set(participants)).join("、")}`,
      `- 纪要段数：${segs.length}（每 5 分钟一段）`,
      "",
      "---",
      ""
    ].join("\n");

    // 尝试让 AI 把各段再归纳成一份总览；失败则用本地拼接
    try {
      const perSegment = segs.map(
        (s) => `【第 ${s.index} 段 · ${formatElapsed(Math.max(0, Math.floor((s.atMs - (joinedAtRef.current || s.atMs)) / 1000)))}】\n${s.markdown}`
      );
      const data = await generateVideoMinutes({
        title: `${room?.title || "视频会议"} · 全程汇总`,
        duration_seconds: totalSeconds,
        participants: Array.from(new Set(participants)),
        chat_lines: perSegment
      });
      if (data.markdown) {
        aggregate += `\n## AI 总览\n\n${data.markdown}\n\n---\n\n## 分段纪要原文\n\n`;
      }
    } catch {
      /* ignore：降级为本地拼接 */
    }
    aggregate += segs
      .map(
        (s) =>
          `### 第 ${s.index} 段 · ${new Date(s.atMs).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}\n\n${s.markdown}`
      )
      .join("\n\n");

    setMinutesText(aggregate);
    setMinutesSource("汇总");
    setSummaryText(aggregate);
    setSummaryOpen(true);
    // 写入历史存储（按会议号，最近 20 场）
    try {
      const code = room ? meetingCodeOf(room) : "";
      const raw = localStorage.getItem("aioffice.video.minutes.history");
      const list = (raw ? JSON.parse(raw) : []) as Array<{
        code: string;
        title: string;
        markdown: string;
        savedAt: number;
      }>;
      const next = [
        {
          code,
          title: room?.title || "视频会议",
          markdown: aggregate,
          savedAt: Date.now()
        },
        ...list.filter((x) => x.code !== code)
      ].slice(0, 20);
      localStorage.setItem("aioffice.video.minutes.history", JSON.stringify(next));
    } catch {
      /* ignore */
    }
    persistResume();
  };

  const copyMinutes = async () => {
    if (!minutesText.trim()) {
      message.info("请先生成纪要");
      return;
    }
    try {
      await navigator.clipboard.writeText(minutesText);
      message.success("纪要已复制");
    } catch {
      message.error("复制失败");
    }
  };

  const iAmHost = Boolean(hostPeerId && localPeerId && hostPeerId === localPeerId);

  const peerLooksScreen = (p: RemotePeer) => {
    if (p.sharing) return true;
    const videoTracks = p.stream?.getVideoTracks().filter((t) => t.readyState !== "ended") || [];
    return videoTracks.some((t) => {
      const surface = (t.getSettings?.() as { displaySurface?: string } | undefined)?.displaySurface;
      return Boolean(surface) || /screen|window|tab|display|屏幕|显示器|共享/i.test(t.label || "");
    });
  };

  // 有人开始共享时，主画面自动切到共享者（如朱兵木）
  useEffect(() => {
    const sharer = remotes.find((p) => peerLooksScreen(p));
    if (sharer) {
      setFocusPeerId(sharer.peerId);
      return;
    }
    if (sharing) {
      setFocusPeerId(null); // 自己共享：主画面回自己
    }
  }, [sharing, remotes.map((p) => `${p.peerId}:${p.sharing}:${peerLooksScreen(p)}`).join("|")]);

  const sharingRemote = remotes.find((p) => peerLooksScreen(p));
  const hostRemote =
    remotes.find((p) => p.isHost || p.peerId === hostPeerId) ||
    (remotes.length === 1 ? remotes[0] : undefined);
  const focusedRemote = focusPeerId ? remotes.find((p) => p.peerId === focusPeerId) : undefined;
  /** 主画面：共享者 > 手动点选 > 主持人 */
  const mainRemote = sharingRemote || focusedRemote || hostRemote;
  const spotlightSelfMain =
    remotes.length === 0 ||
    (sharing && !sharingRemote) ||
    (!sharing && !sharingRemote && !focusedRemote && (iAmHost || !hostRemote));
  const railRemotes = spotlightSelfMain
    ? remotes
    : remotes.filter((p) => p.peerId !== mainRemote?.peerId);

  const transferHostTo = (peerId: string) => {
    setHostMenu(null);
    if (!iAmHost || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      message.warning("仅主持人可转交会控");
      return;
    }
    if (peerId === localPeerId) return;
    try {
      wsRef.current.send(JSON.stringify({ type: "transfer-host", to: peerId }));
      message.loading({ content: "正在转交主持人…", key: "transfer-host", duration: 1.2 });
    } catch {
      message.error("转交失败");
    }
  };

  const openPeerContextMenu = (
    ev: ReactMouseEvent,
    peerId: string,
    name: string
  ) => {
    if (!peerId || peerId === localPeerId) return;
    ev.preventDefault();
    ev.stopPropagation();
    const canTransfer = iAmHost && peerId !== hostPeerId;
    const pad = 8;
    const menuW = 220;
    const menuH = canTransfer ? 104 : 56;
    const x = Math.min(ev.clientX, window.innerWidth - menuW - pad);
    const y = Math.min(ev.clientY, window.innerHeight - menuH - pad);
    setHostMenu({ x: Math.max(pad, x), y: Math.max(pad, y), peerId, name });
  };

  useEffect(() => {
    if (!hostMenu) return;
    const close = () => setHostMenu(null);
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") close();
    };
    window.addEventListener("click", close);
    window.addEventListener("scroll", close, true);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("click", close);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("keydown", onKey);
    };
  }, [hostMenu]);

  const pinPeerMain = (peerId: string) => {
    setFocusPeerId(peerId);
    setRailOpen(true);
  };

  const hostBadge = (isHostBadge: boolean) =>
    isHostBadge ? (
      <span className="meet-badge-host" title="主持人">
        <CrownOutlined />
        <em>主持人</em>
      </span>
    ) : null;

  const shareBadge = (on: boolean) =>
    on ? (
      <span className="meet-badge-share" title="正在共享屏幕">
        <DesktopOutlined />
        <em>共享中</em>
      </span>
    ) : null;

  const selfIsSpeaking =
    Boolean(activeSpeaker) &&
    (activeSpeaker!.id === localPeerId || activeSpeaker!.id === "__local__");

  const renderSelfTile = (slot: "main" | "rail") => (
    <div
      className={`meet-tile is-self${slot === "main" ? " is-main" : " is-rail"}${sharing ? " is-sharing" : ""}${
        iAmHost ? " is-host" : ""
      }${selfIsSpeaking ? " is-speaking" : ""}${
        (!camOn && !sharing) || (sharing && !camOn) ? " is-cam-off" : ""
      }`}
    >
      {iAmHost ? hostBadge(true) : null}
      {sharing ? (
        <div className="meet-share-stage" aria-live="polite">
          <DesktopOutlined />
          <strong>正在共享屏幕</strong>
          <em>本地不回显屏幕画面，对方仍可看到</em>
        </div>
      ) : (
        <video
          ref={(el) => {
            localVideoRef.current = el;
            if (el && localStreamRef.current && camOn) {
              if (el.srcObject !== localStreamRef.current) el.srcObject = localStreamRef.current;
              void el.play().catch(() => undefined);
            }
          }}
          muted
          autoPlay
          playsInline
        />
      )}
      {sharing && camOn && slot === "main" ? (
        <video ref={camPipRef} className="meet-cam-pip" muted autoPlay playsInline title="本人摄像头" />
      ) : null}
      {!camOn && !sharing ? (
        <div className="meet-avatar" aria-hidden>
          <span>{initialOf(displayName)}</span>
        </div>
      ) : null}
      <div className="meet-tile-meta">
        <span className="meet-name">{displayName || "我"}</span>
        {shareBadge(sharing)}
        <span className="meet-you">我</span>
        {!micOn ? (
          <span className="meet-mic-off" title="已静音">
            <AudioMutedOutlined />
          </span>
        ) : null}
      </div>
    </div>
  );

  const renderRemoteTile = (p: RemotePeer, slot: "main" | "rail") => {
    const videoTracks = p.stream?.getVideoTracks().filter((t) => t.readyState !== "ended") || [];
    const peerCamOn = p.camOn !== false;
    const isScreenShare = peerLooksScreen(p);
    const showVideo = (peerCamOn || isScreenShare) && videoTracks.length > 0;
    const isPeerHost = Boolean(p.isHost || p.peerId === hostPeerId);
    const canTransfer = iAmHost && p.peerId !== hostPeerId;
    const peerSpeaking = activeSpeaker?.id === p.peerId;
    return (
    <div
      key={p.peerId}
      role={slot === "rail" ? "button" : undefined}
      tabIndex={slot === "rail" ? 0 : undefined}
      className={`meet-tile${slot === "main" ? " is-main" : " is-rail"}${!showVideo ? " is-cam-off" : ""}${isScreenShare ? " is-screen-share" : ""}${isPeerHost ? " is-host" : ""}${peerSpeaking ? " is-speaking" : ""}`}
      title={
        slot === "rail"
          ? canTransfer
            ? "左键切主画面 · 右键私聊 / 转让主持人"
            : "左键切主画面 · 右键私聊"
          : canTransfer
            ? "右键私聊 / 转让主持人"
            : "右键私聊"
      }
      onClick={
        slot === "rail"
          ? () => {
              pinPeerMain(p.peerId);
            }
          : undefined
      }
      onContextMenu={(ev) => openPeerContextMenu(ev, p.peerId, p.displayName)}
      onKeyDown={
        slot === "rail"
          ? (ev) => {
              if (ev.key === "Enter" || ev.key === " ") {
                ev.preventDefault();
                pinPeerMain(p.peerId);
              }
            }
          : undefined
      }
    >
      {isPeerHost ? hostBadge(true) : null}
      <video
        ref={(el) => {
          if (el) {
            remoteVideosRef.current.set(p.peerId, el);
            if (p.stream && showVideo) playRemoteMedia(p.peerId, p.stream);
          } else remoteVideosRef.current.delete(p.peerId);
        }}
        className={isScreenShare ? "is-screen" : undefined}
        muted
        autoPlay
        playsInline
      />
      {!showVideo ? (
        <div className="meet-avatar" aria-hidden>
          <span>{initialOf(p.displayName)}</span>
        </div>
      ) : null}
      <div className="meet-tile-meta">
        <span className="meet-name">{p.displayName}</span>
        {shareBadge(isScreenShare)}
        {p.micOn === false ? (
          <span className="meet-mic-off" title="已静音">
            <AudioMutedOutlined />
          </span>
        ) : null}
      </div>
    </div>
    );
  };

  const leave = async (opts?: { remoteEnded?: boolean }) => {
    intentionalCloseRef.current = true;
    stopHeartbeat();
    clearReconnectTimer();
    const room = activeRef.current;
    const startedMs = joinedAtRef.current;
    const duration = startedMs ? Math.max(1, Math.floor((Date.now() - startedMs) / 1000)) : elapsed;
    const isHostNow = Boolean(
      hostPeerIdRef.current && peerIdRef.current && hostPeerIdRef.current === peerIdRef.current
    );

    // 主持人主动结束：先通知其他人，再断开
    if (!opts?.remoteEnded && isHostNow && wsRef.current?.readyState === WebSocket.OPEN) {
      try {
        wsRef.current.send(JSON.stringify({ type: "end-meeting" }));
      } catch {
        /* ignore */
      }
    }

    // 会议结束：把所有阶段纪要汇总（必须在 cleanupMeeting 清空 ref 之前）
    if (minutesSegmentsRef.current.length > 0) {
      try {
        await finalizeMinutes();
      } catch {
        /* ignore：汇总失败不影响离会 */
      }
    }

    const recording = await stopRecorder();
    cleanupMeeting();
    // 正常离会/结束：清掉恢复状态，刷新后不再自动回会
    clearMeetingResume();
    setActive(null);

    if (room && startedMs) {
      try {
        await saveVideoSession({
          title: room.title,
          room_name: room.room_name,
          event_id: room.event_id,
          started_at: new Date(startedMs).toISOString(),
          ended_at: new Date().toISOString(),
          duration_seconds: duration,
          account_email: accountEmail,
          recording
        });
        await queryClient.invalidateQueries({ queryKey: ["calendar-video-history"] });
        if (!opts?.remoteEnded) {
          message.success(
            recording && recording.size > 0
              ? `会议已结束，时长 ${formatElapsed(duration)}，合成回放已保存（含参会者）`
              : `会议已结束，时长 ${formatElapsed(duration)}`
          );
        }
      } catch {
        if (!opts?.remoteEnded) {
          message.warning(`会议已结束（时长 ${formatElapsed(duration)}），历史保存失败`);
        }
      }
    } else if (!opts?.remoteEnded) {
      message.info("已离开会议");
    }
  };
  leaveFnRef.current = leave;

  const openPlayback = async (session: VideoSession) => {
    if (!session.has_recording) {
      message.info("该会议没有录制回放");
      return;
    }
    setPlayLoading(true);
    setPlaySession(session);
    try {
      if (playUrl) URL.revokeObjectURL(playUrl);
      const blob = await fetchVideoRecordingBlob(session.id);
      setPlayUrl(URL.createObjectURL(blob));
    } catch {
      setPlaySession(null);
      message.error("无法加载会议回放");
    } finally {
      setPlayLoading(false);
    }
  };

  const closePlayback = () => {
    if (playUrl) URL.revokeObjectURL(playUrl);
    setPlayUrl("");
    setPlaySession(null);
  };

  const deleteMutation = useMutation({
    mutationFn: (sessionId: number) => deleteVideoSession(sessionId),
    onSuccess: (_data, sessionId) => {
      if (playSession?.id === sessionId) closePlayback();
      void queryClient.invalidateQueries({ queryKey: ["calendar-video-history"] });
      message.success("已删除会议记录");
    },
    onError: () => message.error("删除失败")
  });

  // 开始共享时默认小窗；用户可随时点还原回大屏（不再强制锁小窗）
  // 切到 AI 助手 tab 时保持会议小窗，不卸载连接
  useEffect(() => {
    if (preferPip && active) {
      setPipPos((pos) => pos || defaultPipPos());
      setMinimized(true);
    }
  }, [preferPip, active]);

  const minimizeMeeting = () => {
    setEmojiOpen(false);
    setPipPos(defaultPipPos());
    setMinimized(true);
  };

  const restoreMeeting = () => {
    // 共享中也允许回大屏；本地预览仍不回显屏幕轨，避免套娃
    setMinimized(false);
  };

  const onPipPointerDown = (ev: ReactPointerEvent<HTMLDivElement>) => {
    if (ev.button !== 0) return;
    const target = ev.target as HTMLElement;
    if (target.closest(".meet-pip-actions")) return;
    const pos = pipPos || defaultPipPos();
    pipDragRef.current = {
      pointerId: ev.pointerId,
      startX: ev.clientX,
      startY: ev.clientY,
      origX: pos.x,
      origY: pos.y,
      moved: false
    };
    ev.currentTarget.setPointerCapture(ev.pointerId);
  };

  const onPipPointerMove = (ev: ReactPointerEvent<HTMLDivElement>) => {
    const drag = pipDragRef.current;
    if (!drag || drag.pointerId !== ev.pointerId) return;
    const dx = ev.clientX - drag.startX;
    const dy = ev.clientY - drag.startY;
    if (!drag.moved && dx * dx + dy * dy > 16) drag.moved = true;
    if (!drag.moved) return;
    setPipPos(clampPipPos(drag.origX + dx, drag.origY + dy));
  };

  const onPipPointerUp = (ev: ReactPointerEvent<HTMLDivElement>) => {
    const drag = pipDragRef.current;
    if (!drag || drag.pointerId !== ev.pointerId) return;
    const wasDrag = drag.moved;
    pipDragRef.current = null;
    try {
      ev.currentTarget.releasePointerCapture(ev.pointerId);
    } catch {
      /* ignore */
    }
    if (!wasDrag && !(ev.target as HTMLElement).closest(".meet-pip-actions")) {
      restoreMeeting();
    }
  };

  const overlay =
    active &&
    createPortal(
      <div
        className={`calendar-video-overlay${minimized ? " is-minimized" : ""}`}
        role="dialog"
        aria-modal={!minimized}
        aria-label="视频会议"
        style={
          minimized
            ? (() => {
                const pos = pipPos || defaultPipPos();
                return { left: pos.x, top: pos.y, right: "auto", bottom: "auto" };
              })()
            : undefined
        }
      >
        {!minimized ? (
          <button
            type="button"
            className="calendar-video-overlay-mask"
            aria-label="最小化会议"
            onClick={minimizeMeeting}
          />
        ) : null}

        {!minimized ? (
          <div className="calendar-video-modal calendar-video-modal-live">
            <header className="meet-topbar">
              <div className="meet-topbar-left">
                <span className="meet-live-dot" aria-hidden />
                <div className="min-w-0">
                  <div className="meet-title truncate">{active.title}</div>
                <div className="meet-sub truncate">
                  {createFx ? createFxText || "办公会议室正在创建" : status}
                  <em>·</em>
                  {formatElapsed(elapsed)}
                </div>
                </div>
              </div>
              <div className="meet-topbar-right">
                {meetingCodeOf(active) ? (
                  <span
                    className="meet-pill meet-code-pill is-copyable"
                    title="双击复制会议号"
                    onDoubleClick={() => void copyMeetingCode()}
                  >
                    {formatMeetingCode(meetingCodeOf(active))}
                  </span>
                ) : null}
                <span className="meet-pill">
                  <TeamOutlined /> {remotes.length + 1} 人
                </span>
                <button type="button" className="meet-ghost-btn" onClick={copyLink}>
                  <CopyOutlined /> 邀请
                </button>
                <button type="button" className="meet-ghost-btn" title="最小化" onClick={minimizeMeeting}>
                  <CompressOutlined /> 最小化
                </button>
                <button type="button" className="meet-ghost-btn is-danger" onClick={() => void leave()}>
                  <LogoutOutlined /> 离开
                </button>
              </div>
            </header>

            <div className={`meet-live-body${sidePanel ? " has-side" : ""}`}>
            <div className="meet-stage">
              {activeSpeaker ? (
                <div className="meet-speaker-toast" aria-live="polite">
                  <span className="meet-speaker-pulse" aria-hidden />
                  <em>{activeSpeaker.name}</em>
                  <span>正在发言</span>
                </div>
              ) : null}
              <div
                className={`meet-layout${
                  remotes.length === 0
                    ? " is-solo"
                    : railOpen
                      ? " is-spotlight"
                      : " is-spotlight is-rail-collapsed"
                }`}
              >
                <div className="meet-spotlight-main">
                  {spotlightSelfMain
                    ? renderSelfTile("main")
                    : mainRemote
                      ? renderRemoteTile(mainRemote, "main")
                      : renderSelfTile("main")}
                  {remotes.length > 0 ? (
                    <button
                      type="button"
                      className={`meet-rail-toggle${railOpen ? " is-open" : " is-closed"}`}
                      title={railOpen ? "收起参会者" : "展开参会者"}
                      aria-label={railOpen ? "收起参会者" : "展开参会者"}
                      onClick={() => setRailOpen((v) => !v)}
                    >
                      {railOpen ? <RightOutlined /> : <LeftOutlined />}
                    </button>
                  ) : null}
                </div>
                {remotes.length > 0 && railOpen ? (
                  <aside className="meet-spotlight-rail" aria-label="参会者列表">
                    {!spotlightSelfMain ? renderSelfTile("rail") : null}
                    {railRemotes.map((p) => renderRemoteTile(p, "rail"))}
                  </aside>
                ) : null}
              </div>
              <div className="meet-reactions" aria-live="polite">
                {reactions.map((r) => (
                  <span
                    key={r.id}
                    className="meet-reaction-bubble"
                    style={{ left: `${r.x}%` }}
                    title={r.fromName}
                  >
                    <em>{r.emoji}</em>
                    <i>{r.fromName}</i>
                  </span>
                ))}
              </div>
              {createFx ? (
                <MeetCreateFx
                  title={createFxText || "办公会议室正在创建"}
                  detail={
                    status.includes("获取") || status.includes("连接")
                      ? status
                      : "正在准备摄像头、麦克风与会议室…"
                  }
                />
              ) : null}
            </div>

            {sidePanel ? (
              <aside className="meet-side-panel" aria-label={sidePanel === "chat" ? "聊天区" : "AI 纪要"}>
                <div className="meet-side-head">
                  <strong>{sidePanel === "chat" ? "聊天区" : "AI 纪要"}</strong>
                  <button
                    type="button"
                    className="meet-side-close"
                    aria-label="关闭侧栏"
                    onClick={() => setSidePanel(null)}
                  >
                    <CloseOutlined />
                  </button>
                </div>
                {sidePanel === "chat" ? (
                  <>
                    <div className="meet-chat-targets" role="tablist" aria-label="聊天对象">
                      <button
                        type="button"
                        className={`meet-chat-target${chatTarget ? "" : " is-active"}`}
                        onClick={() => setChatTarget(null)}
                      >
                        全员
                      </button>
                      {remotes.map((p) => (
                        <button
                          key={p.peerId}
                          type="button"
                          className={`meet-chat-target${chatTarget === p.peerId ? " is-active" : ""}`}
                          title={`与 ${p.displayName} 私聊`}
                          onClick={() => startPrivateChat(p.peerId, p.displayName)}
                        >
                          {p.displayName || "参会者"}
                        </button>
                      ))}
                    </div>
                    {chatTarget ? (
                      <div className="meet-chat-dm-tip">
                        正在与 <em>{chatTargetName}</em> 私聊（仅双方可见）
                      </div>
                    ) : (
                      <div className="meet-chat-dm-tip is-room">全员可见 · 点上方人名，或右键对方画面选私聊</div>
                    )}
                    <div className="meet-chat-list">
                      {visibleChatMessages.length === 0 ? (
                        <div className="meet-side-empty">
                          {chatTarget
                            ? `向 ${chatTargetName} 发送第一条私聊消息`
                            : "发送消息与参会者同步讨论"}
                        </div>
                      ) : (
                        visibleChatMessages.map((m) => {
                          const badge = (m.roleLabel || "成员").slice(0, 2);
                          const bubble = (
                            <div className="meet-chat-bubble">
                              <span className="meet-chat-name">
                                {m.self ? "我" : m.fromName}
                                {m.scope === "private" ? " · 私聊" : ""}
                              </span>
                              <p>{m.text}</p>
                            </div>
                          );
                          const identity = (
                            <button
                              type="button"
                              className="meet-chat-identity"
                              title={
                                m.self
                                  ? `${m.fromName} · ${m.roleLabel || "成员"}`
                                  : `点击与 ${m.fromName} 私聊`
                              }
                              onClick={() => {
                                if (!m.self && m.peerId) {
                                  startPrivateChat(m.peerId, m.fromName);
                                }
                              }}
                            >
                              {badge}
                            </button>
                          );
                          return (
                            <div
                              key={m.id}
                              className={`meet-chat-row${m.self ? " is-self" : ""}`}
                            >
                              {m.self ? (
                                <>
                                  {bubble}
                                  {identity}
                                </>
                              ) : (
                                <>
                                  {identity}
                                  {bubble}
                                </>
                              )}
                            </div>
                          );
                        })
                      )}
                    </div>
                    <div className="meet-chat-compose">
                      <Input.TextArea
                        className="meet-chat-input"
                        value={chatInput}
                        onChange={(e) => setChatInput(e.target.value.slice(0, 500))}
                        placeholder={
                          chatTarget
                            ? `私聊 ${chatTargetName}，Enter 发送`
                            : "全员消息，Enter 发送"
                        }
                        autoSize={{ minRows: 1, maxRows: 3 }}
                        onPressEnter={(e) => {
                          if (!e.shiftKey) {
                            e.preventDefault();
                            sendChatMessage();
                          }
                        }}
                      />
                      <Button
                        type="primary"
                        className="meet-chat-send"
                        onClick={sendChatMessage}
                        disabled={!chatInput.trim()}
                      >
                        发送
                      </Button>
                    </div>
                  </>
                ) : (
                  <>
                    <div className="meet-minutes-status">
                      <span className={`meet-minutes-live${minutesOn ? " is-on" : ""}`}>
                        <i /> {minutesOn ? "全局监听中" : "未开启监听"}
                      </span>
                      <span className="meet-minutes-meta">
                        {minutesOn
                          ? `每 5 分钟一段 · 已生成 ${minutesSegments.length} 段`
                          : "点击生成后持续监听会议"}
                      </span>
                    </div>
                    {minutesSegments.length > 1 ? (
                      <div className="meet-minutes-tabs">
                        {minutesSegments.map((seg) => (
                          <button
                            type="button"
                            key={seg.index}
                            className={`meet-minutes-tab${
                              minutesText === seg.markdown ? " is-active" : ""
                            }`}
                            title={new Date(seg.atMs).toLocaleTimeString("zh-CN")}
                            onClick={() => {
                              setMinutesText(seg.markdown);
                              setMinutesSource(seg.source);
                            }}
                          >
                            第 {seg.index} 段
                          </button>
                        ))}
                      </div>
                    ) : null}
                    <div className="meet-minutes-body">
                      {minutesText ? (
                        <pre className="meet-minutes-text">{minutesText}</pre>
                      ) : (
                        <div className="meet-side-empty">
                          根据会议标题、参会人、聊天记录与发言动态生成纪要；
                          开启监听后每 5 分钟自动输出一段，会议结束自动汇总。
                          {minutesSource ? `（来源：${minutesSource}）` : ""}
                        </div>
                      )}
                    </div>
                    <div className="meet-minutes-actions">
                      <Button
                        type="primary"
                        className="meet-minutes-btn meet-minutes-btn-primary"
                        icon={<FileTextOutlined />}
                        loading={minutesLoading}
                        onClick={() => void runAiMinutes()}
                      >
                        {minutesOn ? "立即生成一段" : "生成纪要"}
                      </Button>
                      {minutesOn ? (
                        <Button
                          className="meet-minutes-btn meet-minutes-btn-copy"
                          onClick={stopMinutesListening}
                        >
                          停止监听
                        </Button>
                      ) : null}
                      <Button
                        className="meet-minutes-btn meet-minutes-btn-copy"
                        icon={<CopyOutlined />}
                        onClick={() => void copyMinutes()}
                        disabled={!minutesText.trim()}
                      >
                        复制
                      </Button>
                    </div>
                  </>
                )}
              </aside>
            ) : null}
            </div>

            <footer className="meet-dock">
              {emojiOpen ? (
                <div className="meet-emoji-tray" role="listbox" aria-label="表情">
                  {MEET_EMOJIS.map((e) => (
                    <button key={e} type="button" className="meet-emoji-btn" onClick={() => sendReaction(e)}>
                      {e}
                    </button>
                  ))}
                </div>
              ) : null}
              <div className="meet-dock-glass">
                <button
                  ref={micBtnRef}
                  type="button"
                  className={`meet-ctrl meet-ctrl-mic${micOn ? "" : " is-off"}`}
                  onClick={toggleMic}
                >
                  <span className="meet-mic-wave" aria-hidden />
                  {micOn ? <AudioOutlined /> : <AudioMutedOutlined />}
                  <em>{micOn ? "麦克风" : "已静音"}</em>
                </button>
                <button type="button" className={`meet-ctrl${camOn ? "" : " is-off"}`} onClick={() => void toggleCam()}>
                  <VideoCameraOutlined />
                  <em>{camOn ? "摄像头" : "已关闭"}</em>
                </button>
                {canShareScreen ? (
                  <button
                    type="button"
                    className={`meet-ctrl${sharing ? " is-active" : ""}`}
                    onClick={() => void toggleShare()}
                    title={sharing ? "停止共享屏幕" : "共享屏幕"}
                  >
                    <DesktopOutlined />
                    <em>{sharing ? "停共享" : "共享屏"}</em>
                  </button>
                ) : null}
                <button
                  type="button"
                  className={`meet-ctrl${emojiOpen ? " is-active" : ""}`}
                  onClick={() => setEmojiOpen((v) => !v)}
                >
                  <SmileOutlined />
                  <em>表情</em>
                </button>
                <button
                  type="button"
                  className={`meet-ctrl${sidePanel === "chat" ? " is-active" : ""}`}
                  onClick={() => openSidePanel("chat")}
                  title="聊天区"
                >
                  <MessageOutlined />
                  <em>聊天</em>
                  {chatUnread > 0 ? <i className="meet-ctrl-badge">{chatUnread > 9 ? "9+" : chatUnread}</i> : null}
                </button>
                <button
                  type="button"
                  className={`meet-ctrl${sidePanel === "minutes" ? " is-active" : ""}`}
                  onClick={() => openSidePanel("minutes")}
                  title="AI 纪要"
                >
                  <FileTextOutlined />
                  <em>AI纪要</em>
                </button>
                <button type="button" className="meet-ctrl" onClick={minimizeMeeting}>
                  <CompressOutlined />
                  <em>最小化</em>
                </button>
                <button type="button" className="meet-ctrl is-hangup" onClick={() => void leave()}>
                  <LogoutOutlined />
                  <em>结束</em>
                </button>
              </div>
            </footer>
          </div>
        ) : (
          <div
            className={`meet-pip${sharing ? " is-sharing" : ""}`}
            onPointerDown={onPipPointerDown}
            onPointerMove={onPipPointerMove}
            onPointerUp={onPipPointerUp}
            onPointerCancel={onPipPointerUp}
          >
            <div className="meet-pip-main">
              {sharing ? (
                <div className="meet-pip-share-stage">
                  <DesktopOutlined />
                  <strong>共享中</strong>
                </div>
              ) : (
                <video ref={miniVideoRef} muted autoPlay playsInline />
              )}
              {sharing && camOn ? (
                <video ref={camPipRef} className="meet-cam-pip meet-cam-pip-mini" muted autoPlay playsInline />
              ) : null}
              {!sharing && !camOn ? (
                <div className="meet-pip-avatar" aria-hidden>
                  {initialOf(displayName)}
                </div>
              ) : null}
              <div className="meet-pip-meta">
                <span className="meet-live-dot" aria-hidden />
                <strong className="truncate">{active.title}</strong>
                <em>{formatElapsed(elapsed)}</em>
              </div>
            </div>
            <div className="meet-pip-actions">
              <button
                ref={pipMicBtnRef}
                type="button"
                className={`meet-pip-btn meet-pip-mic${micOn ? "" : " is-off"}`}
                onClick={toggleMic}
                title="麦克风"
              >
                <span className="meet-mic-wave" aria-hidden />
                {micOn ? <AudioOutlined /> : <AudioMutedOutlined />}
              </button>
              <button
                type="button"
                className={`meet-pip-btn${camOn ? "" : " is-off"}`}
                onClick={() => void toggleCam()}
                title={camOn ? "关闭摄像头" : "开启摄像头"}
                disabled={sharing}
              >
                <VideoCameraOutlined />
              </button>
              <button type="button" className="meet-pip-btn" onClick={restoreMeeting} title="还原">
                <ExpandOutlined />
              </button>
              <button type="button" className="meet-pip-btn is-danger" onClick={() => void leave()} title="结束">
                <LogoutOutlined />
              </button>
            </div>
          </div>
        )}
      </div>,
      document.body
    );

  const createFxPortal =
    createFx &&
    !active &&
    createPortal(
      <div className="meet-create-fx">
        <div className="meet-create-fx-mask" />
        <MeetCreateFx title={createFxText || "办公会议室正在创建"} detail="请稍候，正在准备会议室…" compact />
      </div>,
      document.body
    );

  const hostMenuPortal =
    hostMenu &&
    createPortal(
      <div
        className="meet-ctx-menu"
        style={{ left: hostMenu.x, top: hostMenu.y }}
        role="menu"
        onClick={(ev) => ev.stopPropagation()}
        onContextMenu={(ev) => ev.preventDefault()}
      >
        <button
          type="button"
          className="meet-ctx-item"
          role="menuitem"
          onClick={() => {
            const { peerId, name } = hostMenu;
            setHostMenu(null);
            startPrivateChat(peerId, name);
          }}
        >
          <MessageOutlined />
          <span>私聊</span>
          <em>{hostMenu.name}</em>
        </button>
        {iAmHost && hostMenu.peerId !== hostPeerId ? (
          <button
            type="button"
            className="meet-ctx-item"
            role="menuitem"
            onClick={() => transferHostTo(hostMenu.peerId)}
          >
            <UserSwitchOutlined />
            <span>转让主持人</span>
            <em>{hostMenu.name}</em>
          </button>
        ) : null}
      </div>,
      document.body
    );

  return (
    <div className="calendar-video">
      {createFxPortal}
      {hostMenuPortal}
      <div className="meet-lobby-hero">
        <div className="meet-lobby-hero-glow" aria-hidden />
        <div className="meet-lobby-hero-row">
          <span className="meet-lobby-badge">
            <VideoCameraOutlined /> LIVE
          </span>
        </div>
        <h3 className="meet-lobby-title">视频会议室</h3>
        <p className="meet-lobby-desc">
          邀请分享 9 位会议号 · 屏幕共享 · 结束后可回看（合成含参会者）
          {iceQuery.data?.turn_configured ? " · TURN 已启用" : ""}
          {(iceQuery.data as { lan_join_origin?: string } | undefined)?.lan_join_origin
            ? ` · 同事请打开 ${(iceQuery.data as { lan_join_origin?: string }).lan_join_origin} 登录后入会`
            : typeof window !== "undefined" &&
                (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1")
              ? " · 局域网入会请设置 WEBRTC_TURN_EXTERNAL_IP 后点邀请"
              : isLanMeetingHintVisible()
                ? ` · 当前局域网 ${window.location.host}`
                : ""}
        </p>
      </div>

      <div className="meet-lobby-create">
        <label className="meet-lobby-label">发起即时会议</label>
        <Input
          value={instantTitle}
          onChange={(e) => setInstantTitle(e.target.value)}
          placeholder="例如：产品评审同步会"
          className="meet-lobby-input"
          disabled={!canCreateMeeting}
          prefix={<UserOutlined className="text-slate-400" />}
        />
        <Button
          type="primary"
          className="meet-lobby-start"
          icon={<VideoCameraOutlined />}
          loading={instantMutation.isPending}
          disabled={!canCreateMeeting}
          onClick={() => instantMutation.mutate()}
          block
        >
          进入会议室
        </Button>
      </div>

      <div className="meet-lobby-create meet-lobby-join-code">
        <label className="meet-lobby-label">输入会议号加入</label>
        <Alert
          type="info"
          showIcon
          className="!mb-3"
          message="双方必须连同一后端才能同房"
          description="请用发起方电脑的局域网地址打开系统（Vite 控制台 Network 那一行，如 http://192.168.x.x:5173），不要各自开 localhost。会议号须为完整 9 位。"
        />
        <Input
          value={joinCodeInput}
          onChange={(e) => setJoinCodeInput(e.target.value.replace(/[^\d\s]/g, "").slice(0, 11))}
          placeholder="例如：100 000 015（9 位）"
          className="meet-lobby-input"
          maxLength={11}
          onPressEnter={() => {
            const code = joinCodeInput.replace(/\D/g, "");
            if (code.length === 9) joinByCodeMutation.mutate(code);
            else message.warning("请输入完整 9 位会议号");
          }}
        />
        <Button
          className="meet-lobby-start meet-lobby-join-btn"
          loading={joinByCodeMutation.isPending}
          disabled={joinCodeInput.replace(/\D/g, "").length !== 9}
          onClick={() => {
            const code = joinCodeInput.replace(/\D/g, "");
            if (code.length !== 9) {
              message.warning("请输入完整 9 位会议号");
              return;
            }
            joinByCodeMutation.mutate(code);
          }}
          block
        >
          加入会议
        </Button>
      </div>

      <div className="meet-lobby-list-head meet-history-head">
        <span>
          <HistoryOutlined /> 会议历史
        </span>
        <em>{historyItems.length}</em>
      </div>
      {historyQuery.isLoading ? (
        <div className="py-4 flex justify-center">
          <Spin size="small" />
        </div>
      ) : !historyItems.length ? (
        <div className="meet-lobby-empty">
          <HistoryOutlined />
          <p>开完会后，这里会显示时长与回放</p>
        </div>
      ) : (
        <div className="meet-lobby-list meet-history-list">
          {historyItems.map((item) => (
            <div key={item.id} className="meet-history-item">
              <span className="meet-lobby-item-icon" aria-hidden>
                <HistoryOutlined />
              </span>
              <span className="meet-lobby-item-main">
                <strong className="truncate">{item.title}</strong>
                <span>
                  {dayjs(item.ended_at).format("MM-DD HH:mm")} · 开了 {item.duration_label || `${item.duration_seconds}秒`}
                </span>
              </span>
              <div className="meet-history-actions">
                <button
                  type="button"
                  className={`meet-history-view${item.has_recording ? "" : " is-disabled"}`}
                  disabled={!item.has_recording || playLoading}
                  onClick={() => void openPlayback(item)}
                >
                  <PlayCircleOutlined /> 查看会议
                </button>
                <Popconfirm
                  title="删除这条会议记录？"
                  description="录制回放也会一并删除"
                  okText="删除"
                  cancelText="取消"
                  okButtonProps={{ danger: true }}
                  onConfirm={() => deleteMutation.mutate(item.id)}
                >
                  <button
                    type="button"
                    className="meet-history-delete"
                    aria-label="删除会议"
                    disabled={deleteMutation.isPending}
                  >
                    <DeleteOutlined />
                  </button>
                </Popconfirm>
              </div>
            </div>
          ))}
        </div>
      )}

      {overlay}

      <Modal
        open={Boolean(playSession)}
        title={playSession ? `回放 · ${playSession.title}` : "会议回放"}
        onCancel={closePlayback}
        footer={null}
        width={840}
        destroyOnHidden
        className="meet-playback-modal"
      >
        {playLoading ? (
          <div className="py-16 flex justify-center">
            <Spin tip="加载录制中…" />
          </div>
        ) : playUrl ? (
          <div className="meet-playback-body">
            <video src={playUrl} controls autoPlay className="meet-playback-video" />
            <p className="meet-playback-meta">
              时长 {playSession?.duration_label}
              {playSession ? ` · ${dayjs(playSession.ended_at).format("YYYY-MM-DD HH:mm")}` : ""}
            </p>
          </div>
        ) : (
          <div className="meet-lobby-empty">暂无回放</div>
        )}
      </Modal>

      <Modal
        open={summaryOpen}
        title="会议纪要汇总"
        onCancel={() => setSummaryOpen(false)}
        onOk={() => setSummaryOpen(false)}
        okText="完成"
        width={860}
        className="meet-summary-modal"
      >
        <div className="meet-summary-toolbar">
          <span>会议已结束，以下为全程纪要汇总（已保存到本地历史）</span>
          <Button
            size="small"
            icon={<CopyOutlined />}
            onClick={() => {
              void navigator.clipboard
                .writeText(summaryText)
                .then(() => message.success("汇总纪要已复制"))
                .catch(() => message.error("复制失败"));
            }}
          >
            复制汇总
          </Button>
        </div>
        <pre className="meet-summary-text">{summaryText}</pre>
      </Modal>
    </div>
  );
}
