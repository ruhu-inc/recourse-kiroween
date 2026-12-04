import { AgentLookDialog } from "./components/AgentLookDialog";
import { normaliseAppearance, setAgentAppearance, useAgentAppearance, type AgentAppearance } from "./lib/agentAppearance";
import { friendlyError } from "./lib/errors";
import { documentsSettling } from "./lib/documentPolling";
import { useGuest, useHandoff, type SignInReason } from "./lib/guestContext";
import { guestChatAvailable, rememberGuestDraft, savedGuestDraft } from "./lib/guest";
import { SignInCard } from "./components/SignInPrompt";
import { isSignInRequired } from "./lib/api";
import { useEffect, useRef, useState } from "react";
import type { Presence } from "./components/AgentPresence";
import { Avatar } from "./components/Avatar";
import { BrandMark } from "./components/BrandMark";
import { ArrowDown, FileText, Lock, MapPin, Menu, PanelRight, RefreshCw, Settings2, SquarePen, UserSearch } from "lucide-react";
import { AppSidebar, type AppView } from "./components/AppSidebar";
import { LawyerDirectory } from "./components/LawyerDirectory";
import { Onboarding } from "./components/Onboarding";
import { accountRole, saveRole, savedRole, type AccountRole } from "./lib/accountRole";
import { Composer, ComposerChip } from "./components/Composer";
import { type PendingUpload } from "./components/MatterDocuments";
import { useToast } from "./components/Toast";
import { factLabel, factValue } from "./lib/factLabels";
import { collapseRequestTurns, turnContent } from "./lib/turnContent";
import { matterTitle } from "./lib/matters";
import { agentInSentence, chosenAgentName } from "./lib/agentName";
import { agentFromLink } from "./lib/handles";
import { entryFromLink } from "./lib/entry";
import { PRACTICE_TABS, parseRoute, routePath, type AppRoute, type PracticeTab } from "./lib/routes";
import { rememberDocumentName } from "./lib/documentNames";
import { ContactStepper } from "./components/ContactStepper";
import { InvitationPrompt } from "./components/InvitationPrompt";
import {
  DocumentPane,
  DocumentPaneContext,
  saveReadingWidth,
  savedReadingWidth,
  type DocumentTarget,
} from "./components/DocumentPane";
import {
  MatterInspector,
  isNearBottom,
  matchWorkspaceShortcut,
  type InspectorTab,
} from "./components/MatterInspector";
import { JurisdictionConfirmation } from "./components/JurisdictionConfirmation";
import { FactCheckCard } from "./components/FactCheckCard";
import { SetupChecklist } from "./components/SetupChecklist";
import { DropOverlay, useFileDrop } from "./components/FileDrop";
import { ChatSettingsDialog } from "./components/ChatSettingsDialog";
import { ChatTitle } from "./components/ChatTitle";
import { HandlePage } from "./components/HandlePage";
import { MatterTimeline, type TimelineItem } from "./components/MatterTimeline";
import { NotificationsPanel } from "./components/NotificationsPanel";
import { OperatorConsole } from "./components/OperatorConsole";
import { ProfessionalConsole } from "./components/ProfessionalConsole";
import { MemoryPage } from "./components/MemoryPage";
import { UsageBudgetsPanel } from "./components/UsageBudgetsPanel";
import {
  resolveNavigationTarget,
  type NotificationNavigationTarget,
  type SafeNotificationView,
} from "./lib/notifications";
import { useNotifications } from "./lib/useNotifications";
import { getLanguage, reconcileAccountLanguage, useT, type MessageKey } from "./i18n/i18n";
import { LanguagePicker } from "./i18n/LanguagePicker";
import { SettingsDialog } from "./components/SettingsDialog";
import { TranslationContext } from "./lib/translation";
import { useConversationWork } from "./lib/useConversationWork";
import { startSourcedResearch } from "./lib/sourcedResearchApi";
import {
  isPreviewChanged,
  keptSelection,
  sendConfirmed,
  sentCount,
  type SendAttempt,
} from "./lib/contactSend";
import {
  ApiError,
  api,
  type Coverage,
  type FactView,
  type InquirySummary,
  type MandatePreview,
  type MatterDocument,
  type MatterItem,
  type MyAgent,
  type AccountView,
  type LawyerMatch,
  type RegistryAgent,
  type TimelineTurn,
  waitForJob,
  ACCEPTED_DOCUMENT_TYPES,
  ACCEPTED_DOCUMENT_HINT,
  isAcceptedDocument,
} from "./lib/api";

// Prompts on the empty chat, in a client's own words. They only fill the
// message box; nothing is sent until the person sends it.
const STARTERS: MessageKey[] = ["home.starters.deposit", "home.starters.dismissed", "home.starters.contract"];

const DEFAULT_GOAL =
  "Ask whether they handle this and what a consultation involves";

// Map one persisted turn to what the timeline renders. Network events carry
// server-resolved names, owner, provenance and the real reply text, so a reload
// shows exactly what happened with correct attribution.
function turnToItem(t: TimelineTurn): TimelineItem {
  const item = turnContent(t);
  // The person's own messages keep their turn, to find a failed reply's message.
  return item.kind === "user"
    ? { ...item, turnId: t.id, at: t.created_at ?? null }
    : { ...item, at: t.created_at ?? null };
}

// How many saved copies of a message the person sent are in the chat, so the
// one shown while sending gives way once the saved one is there.
function sentCopies(items: TimelineItem[], text: string): number {
  return items.filter((item) => item.kind === "user" && !item.research && item.text.trim() === text).length;
}

export function applyNotificationNavigation(
  notice: Pick<SafeNotificationView, "objectType" | "objectId" | "matterId" | "taskId">,
  actions: {
    openMatter: (matterId: string, tab?: InspectorTab) => void;
    openPractice: (tab: "inbox" | "referrals" | "billing" | "agent") => void;
  },
): NotificationNavigationTarget {
  const target = resolveNavigationTarget(notice);
  if (target.kind === "matter") {
    const matterTab: InspectorTab | undefined =
      target.tab ??
      (notice.objectType === "screening" ||
      notice.objectType === "disclosure" ||
      notice.objectType === "exact_consent" ||
      notice.objectType === "held_request"
        ? "sharing"
        : undefined);
    actions.openMatter(target.matterId, matterTab);
    return target;
  }
  if (target.kind === "practice") {
    actions.openPractice(target.tab);
    return target;
  }
  return target;
}


// Where each page lives in the address bar (see lib/routes.ts). A chat is
// /m/<id>; the other pages have a path of their own.
const SIDEBAR_KEY = "recourse.sidebarCollapsed";
function savedSidebarCollapsed(): boolean {
  try { return typeof window !== "undefined" && window.localStorage.getItem(SIDEBAR_KEY) === "1"; }
  catch { return false; }
}

export function routeOf(view: AppView, matterId: string | null, practiceTab: string): AppRoute {
  switch (view) {
    case "chat": return matterId ? { name: "matter", matterId } : { name: "home" };
    case "directory": return { name: "lawyers" };
    case "budgets": return { name: "usage" };
    case "handle": return { name: "account" };
    case "practice": return { name: "practice", tab: asPracticeTab(practiceTab) };
    default: return { name: view };
  }
}

function asPracticeTab(tab: string): PracticeTab {
  return (PRACTICE_TABS as readonly string[]).includes(tab) ? (tab as PracticeTab) : "inbox";
}

// The page a route shows, for routes that are a page rather than a chat.
function viewOf(route: AppRoute | null): AppView | null {
  switch (route?.name) {
    case "lawyers": return "directory";
    case "usage": return "budgets";
    case "account": return "handle";
    case "notifications": case "memory": case "operator": case "practice": return route.name;
    default: return null;
  }
}

// The address the app opened at. An emailed invitation's /invite/<id> becomes
// /?invite=<id>, which the invitation prompt already reads (and keeps until a
// guest has signed in). Null when the page is not the app's own (the design
// preview), in which case the address bar is left alone.
function initialRoute(): AppRoute | null {
  if (typeof window === "undefined") return null;
  const route = parseRoute(window.location.pathname);
  if (route?.name !== "invite") return route;
  const url = new URL(window.location.href);
  url.pathname = "/";
  url.searchParams.set("invite", route.inviteId);
  window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
  return { name: "home" };
}

export function App() {
  const t = useT();
  // Signed-out visitors use the app as guests; `handoff` is what to open
  // right after signing in (their guest chat, or their words when it couldn't
  // be moved into an existing account).
  const guest = useGuest();
  const handoff = useHandoff();
  // Why the chat is asking the guest to sign in, shown above the composer.
  const [signInNeeded, setSignInNeeded] = useState<SignInReason | null>(null);
  // Guest chat switched off: a visitor is told before typing that replies need an account (G1).
  const [guestChatOff, setGuestChatOff] = useState(false);
  useEffect(() => {
    if (!guest.active || guest.started) { setGuestChatOff(false); return; }
    let live = true;
    void guestChatAvailable().then((available) => { if (live) setGuestChatOff(available === false); });
    return () => { live = false; };
  }, [guest.active, guest.started]);
  const [disclosureVersion, setDisclosureVersion] = useState(0);
  const [agent, setAgent] = useState<MyAgent | null>(null);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [matters, setMatters] = useState<MatterItem[] | null>(null);
  const [summary, setSummary] = useState<InquirySummary | null>(null);
  // The persisted timeline (server truth) plus transient local notes (hints
  // that are not conversation turns, cleared when switching matters).
  const [serverItems, setServerItems] = useState<TimelineItem[]>([]);
  const [localNotes, setLocalNotes] = useState<TimelineItem[]>([]);
  const [presence, setPresence] = useState<Presence>("idle");
  // A visitor's words on the home page come back after signing in or a reload (G3).
  const [drafts, setDrafts] = useState<Record<string, string>>(() => {
    const kept = typeof window === "undefined" ? "" : savedGuestDraft();
    const initial: Record<string, string> = {};
    if (kept) initial[""] = kept;
    return initial;
  });
  useEffect(() => {
    // Signed in, the words are in the box now and no longer kept for the visitor.
    rememberGuestDraft(guest.active ? drafts[""] ?? "" : "");
  }, [guest.active, drafts[""]]);
  const [error, setError] = useState<string | null>(null);
  const [factNotice, setFactNotice] = useState<string | null>(null);
  const isNarrowViewport = () =>
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(max-width: 860px)").matches;
  // Unified right-hand Matter Inspector. It starts open only when the window has
  // room for the sidebar, a full reading column and the inspector; on laptops and
  // phones it starts closed so the conversation is not squeezed (one click away).
  // A document open beside the chat, in the inspector's column.
  const [reading, setReading] = useState<DocumentTarget | null>(null);
  const [readingWidth, setReadingWidth] = useState(savedReadingWidth);
  const [inspectorOpen, setInspectorOpen] = useState(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(min-width: 1280px)").matches
      : false);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("facts");
  // A lawyer to open in the Lawyers tab, and at which step.
  const [lawyerFocus, setLawyerFocus] = useState<{ agentId: string; name?: string; step: "check" | "chat"; n: number } | null>(null);
  const openLawyer = (agentId: string, name: string | undefined, step: "check" | "chat") => {
    setLawyerFocus((f) => ({ agentId, name, step, n: (f?.n ?? 0) + 1 }));
    setInspectorTab("lawyers");
    setInspectorOpen(true);
  };
  const [lookOpen, setLookOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [appSettingsOpen, setAppSettingsOpen] = useState(false);
  const look = useAgentAppearance();
  // A strip of icons on wider screens; the choice is remembered in this browser.
  const [sidebarCollapsed, setSidebarCollapsed] = useState(savedSidebarCollapsed);
  useEffect(() => {
    try { window.localStorage.setItem(SIDEBAR_KEY, sidebarCollapsed ? "1" : "0"); } catch { /* storage unavailable */ }
  }, [sidebarCollapsed]);
  const timelineShellRef = useRef<HTMLDivElement | null>(null);
  const nearBottomRef = useRef(true);
  const prevItemCountRef = useRef(0);
  const [hasNewActivity, setHasNewActivity] = useState(false);
  // The address the app opened at; null keeps the address bar as it is.
  const [startRoute] = useState(initialRoute);
  // "Talk to this agent" on a public page opens the app at `?agent=@handle`:
  // Find a lawyer, searching for that handle (Requirement 36.9).
  const [agentLink] = useState(() => agentFromLink(window.location.search));
  // The way in a visitor chose on the signed-out page (`?start=`).
  const [entry] = useState(() => entryFromLink(window.location.search));
  // An emailed firm invitation opens the app at `?invite=<id>`.
  const [inviteLink] = useState(() => new URLSearchParams(window.location.search).get("invite"));
  const [view, setView] = useState<AppView>(
    agentLink || entry === "directory" ? "directory" : entry === "practice" ? "practice"
      : viewOf(startRoute) ?? "chat");
  useEffect(() => {
    if (guest.active || (!agentLink && !entry && !inviteLink)) return;
    const url = new URL(window.location.href);
    url.searchParams.delete("agent");
    url.searchParams.delete("start");
    url.searchParams.delete("invite");
    window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
  }, [agentLink, entry]);
  const [practiceTab, setPracticeTab] = useState<string>(entry === "practice" ? "agent"
    : startRoute?.name === "practice" ? startRoute.tab : "inbox");
  const [chosenRole, setChosenRole] = useState<AccountRole | null>(savedRole);
  const [account, setAccount] = useState<AccountView | null>(null);
  const [accountChecked, setAccountChecked] = useState(false);
  // A lawyer's agent picked in Find a lawyer, selected when the contact list opens.
  const [pendingRecipient, setPendingRecipient] = useState<RegistryAgent | null>(null);
  // Phones: the navigation is a drawer over the page.
  const [navOpen, setNavOpen] = useState(false);
  // Lawyers and firms: how many agents they have and what awaits their review.
  const [practice, setPractice] = useState<{ agents: number; awaitingReview: number } | null>(null);
  const [documents, setDocuments] = useState<MatterDocument[]>([]);
  const [uploads, setUploads] = useState<PendingUpload[]>([]);
  // Contact flow state: the user picks recipients from the real registry, then
  // reviews an exact disclosure preview before anything is granted or sent.
  const [registry, setRegistry] = useState<LawyerMatch[] | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<MandatePreview | null>(null);
  const [sharedKeys, setSharedKeys] = useState<Set<string>>(new Set());
  const [goalInput, setGoalInput] = useState(DEFAULT_GOAL);
  const [questionInput, setQuestionInput] = useState("");
  // Progress of the confirmation in flight, so confirming again after a failure
  // finishes the same send instead of starting a second one.
  const sendAttempt = useRef<SendAttempt | null>(null);
  const selectedMatter = useRef<string | null>(null);
  const selectionVersion = useRef(0);
  const refreshVersion = useRef(0);
  const [loadingMatter, setLoadingMatter] = useState(false);
  // The message just sent, shown in the chat until the server has it.
  const [sending, setSending] = useState<{ text: string; matter: string | null; before: number } | null>(null);
  // A research check is being started from the chat.
  const [researching, setResearching] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const draftKey = selectedMatter.current ?? "";
  const input = drafts[draftKey] ?? "";
  const setInput = (value: string) => setDrafts(previous => ({ ...previous, [draftKey]: value }));
  // Errors not tied to one control, and outcomes of actions, are notifications.
  const notify = useToast();
  useEffect(() => {
    if (error) notify({ tone: "error", message: error });
  }, [error, notify]);
  const conversation = useConversationWork(selectedMatter.current,
    async (id) => refreshMatter(id));
  const notifications = useNotifications(15000, !guest.active);

  // On load: the persistent agent, coverage, and the user's existing matters so
  // they can resume where they left off (nothing lives only in React state).
  useEffect(() => {
    if (guest.active) {
      // A guest has no account, practice or notifications. Nothing is asked of
      // the API until they send something, unless a guest chat already exists.
      setPractice({ agents: 0, awaitingReview: 0 });
      setAccountChecked(true);
      if (guest.started) {
        void loadAgent(); void reloadMatters();
        if (startRoute?.name === "matter") void openMatter(startRoute.matterId);
      } else setMatters([]);
      return;
    }
    void loadAgent();
    // Opened at a chat's address (a link, a reload, a notification): open it
    // now, so the address stays put while the list of chats loads.
    if (startRoute?.name === "matter" && !handoff.openMatterId && !handoff.draft) {
      void openMatter(startRoute.matterId);
    }
    api.coverage().then(setCoverage).catch(() => undefined);
    api
      .listMatters()
      .then((r) => {
        setMatters(r.matters);
        // Just signed in: open the guest chat that moved into the account,
        // or put the visitor's words back when it couldn't be moved.
        if (handoff.openMatterId && r.matters.some((m) => m.id === handoff.openMatterId)) {
          void openMatter(handoff.openMatterId);
        } else if (handoff.draft) {
          setDrafts((d) => ({ ...d, "": handoff.draft! }));
          notify({ tone: "info", title: "You already had an account",
            message: "Your earlier chat couldn't be added to it, so what you wrote is in the message box, ready to send." });
        }
      })
      .catch((e) => setError(friendlyError(e)));
    loadPractice();
    loadAccount();
  }, []);

  // Keep the address bar on the page shown, so reload, Back, Forward and
  // shared links work, and the phone apps can open the same paths. The first
  // sync replaces the entry the app opened at; later moves add an entry.
  const routeMatter = view === "chat" ? selectedMatter.current : null;
  const firstRouteSync = useRef(true);
  useEffect(() => {
    if (!startRoute) return;
    // Read the open chat now, not from render: opening one sets it at once.
    const route = routeOf(view, view === "chat" ? selectedMatter.current : null, practiceTab);
    const path = routePath(route);
    const first = firstRouteSync.current;
    firstRouteSync.current = false;
    if (window.location.pathname === path) return;
    const url = path + window.location.search + window.location.hash;
    if (first) window.history.replaceState(window.history.state, "", url);
    else window.history.pushState(null, "", url);
  }, [view, routeMatter, practiceTab]);

  // Back and Forward show the page in the address.
  const showRoute = useRef<(route: AppRoute | null) => void>(() => undefined);
  showRoute.current = (route) => {
    if (!route) return;
    if (route.name === "home") {
      if (view !== "chat" || selectedMatter.current) newChat();
    } else if (route.name === "matter") {
      if (selectedMatter.current !== route.matterId) void openMatter(route.matterId);
      else setView("chat");
    } else if (route.name === "practice") {
      openPractice(route.tab);
    } else if (route.name === "lawyers" && guest.active) {
      guest.requireSignIn("directory");
    } else {
      const next = viewOf(route);
      if (next) { setNavOpen(false); setView(next); }
    }
  };
  useEffect(() => {
    if (!startRoute) return;
    const onPop = () => showRoute.current(parseRoute(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  async function loadAgent() {
    try {
      const a = await api.myAgent();
      setAgent(a);
      setAgentAppearance(normaliseAppearance(a.appearance));
    } catch (e) {
      if (!guest.active) setError(friendlyError(e));
    }
  }

  // The role saved on the account. A choice made on this device before the
  // account could record it is saved now.
  async function loadAccount() {
    try {
      let current = await api.account();
      const cached = savedRole();
      if (!current.account_role && cached) current = await api.setAccountRole(cached);
      if (current.account_role) saveRole(current.account_role);
      // The account's language wins once chosen; an account still on the
      // default takes the language in use on this device.
      const toSave = reconcileAccountLanguage(current.preferred_language);
      if (toSave && !current.is_guest) current = await api.setAccountLanguage(toSave).catch(() => current);
      setAccount(current);
    } catch {
      // Unavailable: the device's cached choice is used meanwhile.
    } finally {
      setAccountChecked(true);
    }
  }

  // Anyone can set up a practice; only those with an agent see its counts.
  async function loadPractice() {
    try {
      const profiles = await api.myProfiles();
      const inbox = profiles.length ? await api.reviewInbox().catch(() => null) : null;
      setPractice({ agents: profiles.length, awaitingReview: inbox?.reviews.length ?? 0 });
    } catch {
      setPractice({ agents: 0, awaitingReview: 0 });
    }
  }

  async function reloadMatters() {
    try { setMatters((await api.listMatters()).matters); } catch (e) { setError(friendlyError(e)); }
  }

  // Documents on the open matter. While one is being scanned or read, or was
  // just uploaded and waits for its scan, check again every few seconds.
  async function loadDocuments(id: string) {
    try {
      const { documents: docs } = await api.listDocuments(id);
      if (selectedMatter.current === id) setDocuments(docs);
    } catch {
      // Document storage can be switched off; the panel then shows none.
      if (selectedMatter.current === id) setDocuments([]);
    }
  }
  const documentsBusy = documentsSettling(documents);
  useEffect(() => {
    const id = summary?.inquiry.id;
    if (!id || !documentsBusy) return;
    const timer = setTimeout(() => loadDocuments(id), 3000);
    return () => clearTimeout(timer);
  }, [summary?.inquiry.id, documentsBusy, documents]);

  function note(item: TimelineItem) {
    setLocalNotes((n) => [...n, item]);
  }

  async function refreshMatter(id: string) {
    if (selectedMatter.current !== id) return;
    const version = ++refreshVersion.current;
    const [s, t] = await Promise.all([api.summary(id), api.timeline(id)]);
    if (selectedMatter.current !== id || version !== refreshVersion.current) return;
    setSummary(s);
    setServerItems(collapseRequestTurns(t.turns).map(turnToItem));
  }

  // Renaming a chat changes only the person's own name for it (manual test A9).
  async function renameChat(id: string, name: string) {
    const updated = await api.renameMatter(id, name);
    setSummary((s) => (s && s.inquiry.id === id ? { ...s, inquiry: { ...s.inquiry, title: updated.title ?? null } } : s));
    setMatters((list) => list?.map((m) => (m.id === id ? { ...m, title: updated.title ?? null } : m)) ?? list);
  }

  function resetContactFlow() {
    sendAttempt.current = null;
    setRegistry(null);
    setSelected(new Set());
    setPreview(null);
    setSharedKeys(new Set());
    setGoalInput(DEFAULT_GOAL);
    setQuestionInput("");
  }

  async function openMatter(id: string, targetTab?: InspectorTab) {
    const version = ++selectionVersion.current;
    selectedMatter.current = id;
    setLoadingMatter(true);
    setSummary(null);
    setServerItems([]);
    setError(null);
    setFactNotice(null);
    if (targetTab) {
      setInspectorTab(targetTab);
      setInspectorOpen(true);
    } else if (isNarrowViewport()) {
      setInspectorOpen(false);
    }
    setNavOpen(false);
    setView("chat");
    setPresence("thinking");
    setReading(null);
    try {
      resetContactFlow();
      setLocalNotes([]);
      setDocuments([]);
      setUploads([]);
      await refreshMatter(id);
      if (selectionVersion.current === version && !guest.active) void loadDocuments(id);
    } catch (e) {
      if (selectionVersion.current === version) setError(friendlyError(e));
    } finally {
      if (selectionVersion.current === version) { setPresence("idle"); setLoadingMatter(false); }
    }
  }

  // A new chat is an empty conversation; the matter is created by the first
  // message or document, so an abandoned blank chat leaves nothing behind.
  function newChat() {
    setSignInNeeded(null);
    selectionVersion.current++;
    selectedMatter.current = null;
    setPresence("idle");
    setLoadingMatter(false);
    if (isNarrowViewport()) setInspectorOpen(false);
    setNavOpen(false);
    setView("chat");
    setSummary(null);
    setServerItems([]);
    setLocalNotes([]);
    setDocuments([]);
    setUploads([]);
    setReading(null);
    resetContactFlow();
    setFactNotice(null);
    setError(null);
  }

  async function createMatter(): Promise<string> {
    const version = selectionVersion.current;
    // The conversation starts in the interface language (Requirement 6.1).
    const inq = await api.createInquiry({ conversation_language: getLanguage() });
    if (version !== selectionVersion.current) return inq.id;
    selectedMatter.current = inq.id;
    resetContactFlow();
    setLocalNotes([]);
    await refreshMatter(inq.id);
    void reloadMatters();
    return inq.id;
  }

  async function send() {
    const text = input.trim();
    if (loadingMatter || selectedMatter.current !== (summary?.inquiry.id ?? null) || !text || conversation.pending || presence === "working") return;
    setInput("");
    setPresence("working");
    setError(null);
    let id = summary?.inquiry.id ?? null;
    // Shown in the chat at once, marked as sending, until the saved message
    // comes back with the matter.
    setSending({ text, matter: id, before: sentCopies(serverItems, text) });
    try {
      if (!id) {
        id = await createMatter();
        const created = id;
        setSending((s) => s && s.text === text ? { ...s, matter: created } : s);
      }
      if (guest.active && !guest.started) { guest.markStarted(); void loadAgent(); }
      await conversation.submit(text, id);
      await refreshMatter(id);
      void reloadMatters();
      if (guest.active) guest.refreshAllowance();
    } catch (e) {
      if (!id || selectedMatter.current === id) {
        setInput(text);
        if (isSignInRequired(e)) {
          // Out of free replies (or guest chat unavailable): ask, in the chat
          // when there is one, and keep what they wrote.
          if (e.reason === "free_replies_used" && id) setSignInNeeded("free_replies_used");
          else guest.requireSignIn(e.reason === "free_replies_used" || e.reason === "start_chat"
            ? e.reason : "account_needed");
        } else setError(friendlyError(e));
      }
    } finally {
      setSending((s) => s && s.text === text ? null : s);
      if (!id || selectedMatter.current === id) setPresence("idle");
    }
  }

  // Try again on a failed reply: the same message runs again on the server, so
  // it is not shown twice. A research request is started again as before.
  async function retryReply() {
    const id = summary?.inquiry.id;
    if (!id || !failedReply || retrying) return;
    if (lastAsked?.kind === "user" && lastAsked.research) {
      await startResearch(lastAsked.text);
      return;
    }
    setRetrying(true);
    setError(null);
    try {
      await conversation.rerun(failedReply, id);
    } catch (e) {
      if (isSignInRequired(e)) {
        if (e.reason === "free_replies_used") setSignInNeeded("free_replies_used");
        else guest.requireSignIn("account_needed");
      } else if (selectedMatter.current === id) setError(friendlyError(e));
    } finally {
      setRetrying(false);
    }
  }

  // A research check from the chat (under your agent's latest reply), the
  // same one the Inspector's Research tab starts. Its question shows in the
  // chat marked as a research request, and its answer arrives there too.
  async function startResearch(question: string) {
    const id = summary?.inquiry.id;
    if (!id || researching) return;
    setResearching(true);
    try {
      await startSourcedResearch(id, {
        client_request_id: crypto.randomUUID(),
        question: question.slice(0, 4000),
        current_law: true,
        as_of_omitted: false,
      });
      notify({ tone: "info", message: t("chat.researchStarted") });
      conversation.refresh();
      await refreshMatter(id);
    } catch (e) {
      if (selectedMatter.current === id) setError(friendlyError(e));
    } finally {
      setResearching(false);
    }
  }

  // Attach documents: on an empty chat this starts the matter they belong to.
  async function attach(files: File[]) {
    if (guest.active) { guest.requireSignIn("account_needed"); return; }
    if (loadingMatter || selectedMatter.current !== (summary?.inquiry.id ?? null)) return;
    setError(null);
    let id = summary?.inquiry.id ?? null;
    const pending = files.map((f) => ({ key: crypto.randomUUID(), name: f.name, type: f.type }));
    setUploads((u) => [...u, ...pending]);
    try {
      if (!id) id = await createMatter();
      if (isNarrowViewport()) setInspectorOpen(false);
      for (const [i, file] of files.entries()) {
        try {
          const { document, deduplicated } = await api.uploadDocument(id, file);
          rememberDocumentName(document.id, file.name);
          if (selectedMatter.current === id) note({ kind: "system", text: deduplicated
            ? `${file.name} was already on this matter.`
            : `You added ${file.name}. It is checked for safety and read before your agent uses it.` });
          notify({ tone: "success", message: `${file.name} added to this matter.`, group: "upload" });
        } catch (e) {
          notify({ tone: "error", title: `${file.name} was not added`, message: friendlyError(e), group: "upload" });
        } finally {
          setUploads((u) => u.filter((x) => x.key !== pending[i].key));
        }
      }
      await loadDocuments(id);
    } catch (e) {
      setUploads((u) => u.filter((x) => !pending.some((p) => p.key === x.key)));
      setError(friendlyError(e));
    }
  }

  // --- Fact confirm / reject / correct --------------------------------------
  async function confirmFact(f: FactView) {
    if (!summary) return;
    const id = summary.inquiry.id;
    try {
      await api.confirmFact(f.id);
      notify({ tone: "success", message: `Saved. ${factLabel(f.key)}: ${factValue(f.value)}.` });
      if (selectedMatter.current === id) {
        setFactNotice(null);
        resetContactFlow();
        await refreshMatter(id);
      }
    } catch (e) {
      if (selectedMatter.current === id) setError(friendlyError(e));
    }
  }

  async function rejectFact(f: FactView) {
    if (!summary) return;
    const id = summary.inquiry.id;
    try {
      await api.rejectFact(f.id);
      notify({ tone: "info", message: `Removed “${factValue(f.value)}”. It won't be used or shared.` });
      if (selectedMatter.current === id) {
        setFactNotice(null);
        await refreshMatter(id);
      }
    } catch (e) {
      if (selectedMatter.current === id) setError(friendlyError(e));
    }
  }

  // "No, that's wrong" in the question card, with the right detail typed in
  // (or the state picked): saved as the person's own, confirmed fact.
  async function correctSuggestion(f: FactView, value: string) {
    if (!summary) return;
    const id = summary.inquiry.id;
    try {
      await api.correctFact(f.id, value, f.version);
      notify({ tone: "success", message: `Saved. ${factLabel(f.key)}: ${factValue(value)}.` });
      if (selectedMatter.current === id) {
        setFactNotice(null);
        resetContactFlow();
        await refreshMatter(id);
      }
    } catch (e) {
      if (selectedMatter.current === id) {
        if (e instanceof ApiError && e.status === 412) await refreshMatter(id);
        setError(friendlyError(e));
      }
    }
  }

  async function correctFact(f: FactView, newValue: string) {
    if (!summary) return;
    const id = summary.inquiry.id;
    try {
      await api.correctFact(f.id, newValue, f.version);
      if (selectedMatter.current !== id) return;
      // The server invalidated everything that depended on the old value.
      setFactNotice(
        "Corrected. Any pending preview, unused permission or unsent draft that " +
        "included the old value now needs fresh approval."
      );
      resetContactFlow();
      await refreshMatter(id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 412) {
        // The fact changed since this screen loaded: show the latest, do not
        // overwrite blindly.
        await refreshMatter(id);
        setFactNotice(
          `“${f.key}” changed elsewhere since you opened it. The latest value is now shown — re-apply your correction if it is still needed.`
        );
        throw e;
      }
      setError(friendlyError(e));
      throw e;
    }
  }

  // Step 2: discover real published professionals and let the user choose.
  // Step 1 of contacting a lawyer: who. A lawyer already chosen (in Find a
  // lawyer, or from the Lawyers tab with skipToShare) is ticked; from the
  // Lawyers tab the stepper goes straight on to what to share.
  async function openRecipientPicker(preselect?: string, skipToShare = false) {
    if (guest.active) { guest.requireSignIn("directory"); return; }
    if (!summary || !agent) return;
    const version = selectionVersion.current;
    const wanted = preselect ?? pendingRecipient?.agent_id;
    setError(null);
    setPreview(null);
    setPresence("thinking");
    try {
      // Suggested from this matter, best fit first, each with its reasons.
      const { matches: agents } = await api.lawyerMatches(summary.inquiry.id);
      if (selectionVersion.current !== version) return;
      setRegistry(agents);
      const found = Boolean(wanted && agents.some((a) => a.agent_id === wanted));
      if (found) setSelected(new Set([wanted!]));
      setPendingRecipient(null);
      if (found && skipToShare) {
        setPresence("idle");
        await buildPreview([wanted!]);
        return;
      }
    } catch (e) {
      if (selectionVersion.current === version) setError(friendlyError(e));
    } finally {
      if (selectionVersion.current === version) setPresence("idle");
    }
  }

  // Open a document beside the chat. On a phone it is a sheet over the chat,
  // so the inspector sheet it was opened from closes first.
  function openDocument(target: DocumentTarget) {
    if (isNarrowViewport()) setInspectorOpen(false);
    setReading(target);
  }

  // From the Lawyers tab: contact this lawyer, starting at what to share.
  function contactFromLawyers(agentId: string) {
    if (isNarrowViewport()) setInspectorOpen(false);
    void openRecipientPicker(agentId, true);
  }

  function toggleRecipient(agentId: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(agentId)) next.delete(agentId);
      else next.add(agentId);
      return next;
    });
  }

  // Step 3: build the disclosure preview for the chosen recipients. Requests all
  // confirmed fact keys so the user can choose which to include; the server
  // resolves their current confirmed values and binds a preview hash.
  async function buildPreview(ids: string[] = Array.from(selected)) {
    if (!summary || !agent || ids.length === 0) return;
    const version = selectionVersion.current;
    setError(null);
    setPresence("thinking");
    try {
      const allConfirmed = summary.confirmed_facts.map((f) => f.key);
      const suggestedQuestion =
        questionInput.trim() ||
        "Do you handle this kind of matter, and what does a consultation involve?";
      const pv = await api.previewMandate({
        grantee_agent_id: agent.agent_id,
        matter_id: summary.inquiry.id,
        goal: goalInput.trim() || DEFAULT_GOAL,
        question: suggestedQuestion,
        recipient_agent_ids: ids,
        message_types: ["service_query"],
        requested_fact_keys: allConfirmed,
      });
      if (selectionVersion.current !== version) return;
      setPreview(pv);
      setQuestionInput(suggestedQuestion);
      setSharedKeys(new Set()); // nothing pre-ticked (minimal by default)
    } catch (e) {
      if (selectionVersion.current === version) setError(friendlyError(e));
    } finally {
      if (selectionVersion.current === version) setPresence("idle");
    }
  }

  function toggleFact(key: string) {
    setSharedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  // Step 4: on explicit confirmation, rebuild the package with exactly the
  // chosen facts (so the hash binds the user's selection). It is granted only if
  // it still matches what this screen showed; otherwise the current details are
  // shown and the user confirms again. Then a thread is opened ON THIS MATTER
  // and the request sent to each recipient, once. Outcomes are recorded
  // server-side and replayed from the timeline.
  async function confirmAndSend() {
    if (!summary || !agent || !preview) return;
    const matterId = summary.inquiry.id;
    const question = questionInput.trim();
    if (!question) {
      setError("Type the question you want to ask before sending.");
      return;
    }
    const shown = preview;
    const total = shown.recipients.length;
    setError(null);
    setPresence("working");
    try {
      let held = 0;
      const jobs = await sendConfirmed(api, sendAttempt, {
        agentId: agent.agent_id,
        matterId,
        shown,
        chosenKeys: Array.from(sharedKeys),
        goal: goalInput.trim() || shown.goal,
        question,
      }, undefined, count => { held = count; });
      setDisclosureVersion(v => v + 1);
      if (selectedMatter.current === matterId) resetContactFlow();
      if (held && total === 1) openLawyer(shown.recipients[0].agent_id, shown.recipients[0].display_name, "check");
      notify({ tone: held ? "info" : "success", message: held
        ? (total === 1
          ? `Not sent yet. Because you edited the question or shared facts, ${shown.recipients[0].display_name} first needs a conflict check. It's open in the Lawyers tab.`
          : `${total - held} sent. ${held} need a conflict check before they can go; see the Lawyers tab.`)
        : total === 1
        ? `Request sent to ${shown.recipients[0].display_name}.`
        : `Request sent to ${total} professional agents.` });
      await refreshMatter(matterId);
      // Wait for the durable worker; then replay the recorded outcomes.
      const settled = await Promise.all(jobs.map((j) => waitForJob(j)));
      await refreshMatter(matterId);
      if (selectedMatter.current === matterId
        && settled.some((s) => s.state !== "done" && s.state !== "failed")) {
        note({
          kind: "system",
          text: "Some requests are still being processed. Reload the matter to see their replies.",
        });
      }
    } catch (e) {
      if (selectedMatter.current !== matterId) return;
      if (isPreviewChanged(e)) {
        await showCurrentPreview(matterId, shown);
        return;
      }
      const sent = sentCount(sendAttempt.current);
      setError(sent > 0
        ? `${friendlyError(e)} — ${sent} of ${total} requests were sent. Confirm again to send the rest; nothing is sent twice.`
        : friendlyError(e));
      // Show what did go out, so the next step is not a guess.
      if (sent > 0) refreshMatter(matterId).catch(() => undefined);
    } finally {
      setPresence("idle");
    }
  }

  // Something the user was shown is no longer true. Redraw the preview from live
  // state and leave the decision with them: nothing was granted or sent.
  async function showCurrentPreview(matterId: string, shown: MandatePreview) {
    if (!agent) return;
    try {
      const current = await api.summary(matterId);
      const pv = await api.previewMandate({
        grantee_agent_id: agent.agent_id,
        matter_id: matterId,
        goal: goalInput.trim() || shown.goal,
        question: questionInput.trim(),
        recipient_agent_ids: shown.recipients.map((r) => r.agent_id),
        message_types: shown.message_types,
        requested_fact_keys: current.confirmed_facts.map((f) => f.key),
      });
      if (selectedMatter.current !== matterId) return;
      setSummary(current);
      setPreview(pv);
      setSharedKeys((ticked) => keptSelection(shown, pv, ticked));
      setError(
        "Nothing was sent. A fact, a recipient or a limit changed after this preview " +
        "was opened. It now shows the current details: review them and confirm again."
      );
    } catch (e) {
      if (selectedMatter.current !== matterId) return;
      resetContactFlow();
      setError(
        "Nothing was sent. The details changed after the preview was opened and it " +
        `could not be rebuilt: ${friendlyError(e)}`
      );
    }
  }

  // Personal by default for anyone who already has chats; a new account chooses.
  const role: AccountRole | null = guest.active ? "personal"
    : accountRole(account, chosenRole, practice?.agents ?? 0) ?? (matters && matters.length > 0 ? "personal" : null);

  function chooseRole(next: AccountRole) {
    if (guest.active) { guest.requireSignIn(next === "professional" ? "practice" : "account_needed"); return; }
    saveRole(next);
    setChosenRole(next);
    setAccount((a) => (a ? { ...a, account_role: next } : a));
    api.setAccountRole(next).then(setAccount).catch(() => notify({
      tone: "info", message: "Your choice is kept on this device and will be saved to your account next time.",
    }));
    setNavOpen(false);
    // Someone who came from a public page's link goes on to that agent.
    if (agentLink || entry === "directory") setView("directory");
    else if (next === "professional") { setPracticeTab("agent"); setView("practice"); }
    else setView("chat");
  }

  function openPractice(tab?: string) {
    if (guest.active) { guest.requireSignIn("practice"); return; }
    setNavOpen(false);
    if (isNarrowViewport()) setInspectorOpen(false);
    if (tab) setPracticeTab(tab);
    setView("practice");
  }

  // From Find a lawyer: open the matter with that agent selected, ready for the
  // person to review what will be shared. A new matter needs its facts first.
  async function askAgent(target: RegistryAgent, matterId: string | null) {
    setPendingRecipient(target);
    if (!matterId) {
      newChat();
      setPendingRecipient(target);
      return;
    }
    if (summary?.inquiry.id !== matterId) await openMatter(matterId);
    if (selectedMatter.current !== matterId) return;
    setView("chat");
  }
  // Open the contact list once the matter is shown, if a lawyer is waiting.
  useEffect(() => {
    if (view === "chat" && pendingRecipient && summary?.inquiry.jurisdiction && !registry && !preview) {
      void openRecipientPicker();
    }
  }, [view, pendingRecipient, summary?.inquiry.id, summary?.inquiry.jurisdiction]);

  function openNotificationTarget(notice: SafeNotificationView) {
    applyNotificationNavigation(notice, {
      openMatter: (matterId, tab) => {
        void openMatter(matterId, tab);
      },
      openPractice: (tab) => {
        openPractice(tab);
      },
    });
  }

  const needsJurisdiction = summary != null && !summary.inquiry.jurisdiction;
  // What the person last asked, for "Try again" when its reply failed.
  const lastAsked = [...serverItems].reverse().find((item) => item.kind === "user");
  // The latest message's failed reply (D10). Shown under that message, also
  // after a reload, and run again by Try again rather than sent twice.
  const latestRequest = conversation.requests[0];
  const failedReply = latestRequest?.state === "failed" && lastAsked?.kind === "user"
    && (!lastAsked.turnId || lastAsked.turnId === latestRequest.user_turn_id) ? latestRequest : null;
  const sendingShown = sending && sending.matter === (summary?.inquiry.id ?? null)
    && sentCopies(serverItems, sending.text) <= sending.before;
  const items: TimelineItem[] = [
    ...serverItems.map((item) => failedReply && item === lastAsked && item.kind === "user"
      ? { ...item, noReply: true } : item),
    ...localNotes,
    ...(sendingShown ? [{ kind: "user" as const, text: sending.text, sending: true }] : [])];
  const busy = loadingMatter || selectedMatter.current !== (summary?.inquiry.id ?? null) || Boolean(conversation.pending) || presence === "working";
  // Files can be dropped wherever the paperclip is shown: home, or a chat
  // that isn't reviewing what to share or choosing who to contact.
  // Files dropped or chosen outside the composer: unsupported ones are named
  // and turned away, the rest added as the paperclip adds them.
  function addFiles(files: File[]) {
    const refused = files.filter((f) => !isAcceptedDocument(f));
    for (const f of refused) {
      notify({ tone: "error", title: `${f.name} was not added`, message: `Recourse accepts ${ACCEPTED_DOCUMENT_HINT}.`, group: "upload" });
    }
    const accepted = files.filter(isAcceptedDocument);
    if (accepted.length) void attach(accepted);
  }
  const fileDrop = useFileDrop(view === "chat" && !busy && !preview && !registry, addFiles);
  // The agent's chosen name, else "Your agent" (a sentence start) or "your agent" (mid-sentence).
  const agentName = chosenAgentName(agent?.display_name) ?? t("chat.yourAgent");
  const agentMid = agentInSentence(agent?.display_name, t("chat.yourAgent"));
  const composerHint = t("composer.hint", { agent: agentName });
  // What applies to the next message: who can see it, and which law the agent uses.
  const privacyChip = (
    <ComposerChip icon={<Lock size={13} aria-hidden="true" />}
      title={t("composer.privateTitle", { agent: agentMid })}>
      {t("composer.private")}
    </ComposerChip>
  );
  // The "not confirmed" chip leads to the next step: the proposed jurisdiction
  // to confirm, else a place to pick, else a message started for the person.
  function showJurisdictionStep() {
    const proposed = summary?.open_questions.some((f) => f.key === "jurisdiction");
    // The question card waits as one line until opened; open it first.
    const closed = proposed ? document.querySelector<HTMLButtonElement>(".fact-check-open") : null;
    if (closed) {
      closed.click();
      setTimeout(showJurisdictionStep, 0);
      return;
    }
    const step = document.querySelector<HTMLElement>(proposed ? ".fact-check" : ".jurisdiction-confirmation");
    step?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    // The first answer, not the card's close button.
    const choice = step?.querySelector<HTMLButtonElement>(
      '.fact-check-option[tabindex="0"]:not([disabled]), .fact-actions button:not([disabled])');
    if (choice) { choice.focus({ preventScroll: true }); return; }
    if (!input.trim()) setInput("This is happening in ");
    const field = document.querySelector<HTMLTextAreaElement>(".composer textarea");
    if (field) {
      field.focus();
      requestAnimationFrame(() => field.setSelectionRange(field.value.length, field.value.length));
    }
  }
  // The open chat's title, with its list preview when it has no topic yet.
  const openTitle = summary
    ? matterTitle({ ...summary.inquiry, preview: matters?.find((m) => m.id === summary.inquiry.id)?.preview })
    : "";
  const chatTools = summary && <>
    {summary.inquiry.jurisdiction
      ? <ComposerChip icon={<MapPin size={13} aria-hidden="true" />}
          title={`${agentName} applies the law of ${summary.inquiry.jurisdiction} in this chat.`}>
          {summary.inquiry.jurisdiction}
        </ComposerChip>
      : <ComposerChip tone="warning" icon={<MapPin size={13} aria-hidden="true" />}
          title="Confirm where this happened so the right law is used."
          onClick={showJurisdictionStep}>
          Jurisdiction not confirmed
        </ComposerChip>}
    {privacyChip}
  </>;

  // Workspace keyboard shortcuts: ⌘./Ctrl+. toggles the inspector, ⌘\/Ctrl+\ toggles the sidebar.
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const action = matchWorkspaceShortcut(e);
      if (action === "toggle-inspector") {
        e.preventDefault();
        setInspectorOpen((open) => !open);
      } else if (action === "toggle-sidebar") {
        e.preventDefault();
        if (isNarrowViewport()) {
          setNavOpen((open) => !open);
        } else {
          setSidebarCollapsed((collapsed) => !collapsed);
        }
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // Smart near-bottom auto-scroll and "New activity" jump pill.
  useEffect(() => {
    nearBottomRef.current = true;
    prevItemCountRef.current = 0;
    setHasNewActivity(false);
  }, [summary?.inquiry.id]);

  useEffect(() => {
    const el = timelineShellRef.current?.querySelector<HTMLElement>(".timeline");
    if (!el) return;
    const onScroll = () => {
      const near = isNearBottom(el.scrollTop, el.clientHeight, el.scrollHeight);
      nearBottomRef.current = near;
      if (near) setHasNewActivity(false);
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, [summary?.inquiry.id]);

  useEffect(() => {
    const prev = prevItemCountRef.current;
    prevItemCountRef.current = items.length;
    if (items.length <= prev) return;
    const el = timelineShellRef.current?.querySelector<HTMLElement>(".timeline");
    if (nearBottomRef.current) {
      if (el && typeof el.scrollTo === "function") {
        el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
      }
      setHasNewActivity(false);
    } else {
      setHasNewActivity(true);
    }
  }, [items.length]);

  function jumpToLatest() {
    const el = timelineShellRef.current?.querySelector<HTMLElement>(".timeline");
    if (el && typeof el.scrollTo === "function") {
      el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    }
    nearBottomRef.current = true;
    setHasNewActivity(false);
  }

  const isOperator = account?.is_operator === true;

  // Saving a new look: shown at once, then saved to the agent; put back if saving fails.
  async function saveLook(next: AgentAppearance) {
    const before = look;
    setAgentAppearance(next);
    try {
      const saved = await api.setAgentAppearance(next);
      setAgent(saved);
      setAgentAppearance(normaliseAppearance(saved.appearance));
      notify({ tone: "success", message: `${agentInSentence(saved.display_name, t("chat.yourAgent"), { start: true })}'s new look is saved.` });
    } catch (e) {
      setAgentAppearance(before);
      throw new Error(friendlyError(e));
    }
  }

  const sidebar = (<>
    <AppSidebar
      matters={matters}
      selectedId={summary?.inquiry.id ?? null}
      view={view}
      role={role ?? "personal"}
      practiceTab={practiceTab}
      practice={practice}
      unreadNotifications={notifications.unreadCount}
      isOperator={isOperator}
      open={navOpen}
      onClose={() => setNavOpen(false)}
      collapsed={sidebarCollapsed}
      onToggleCollapsed={() => setSidebarCollapsed((collapsed) => !collapsed)}
      onSignIn={guest.active ? () => guest.openAuth("sign_in") : undefined}
      onNewChat={newChat}
      onOpenMatter={(id) => void openMatter(id)}
      onOpenPractice={openPractice}
      onOpenDirectory={() => {
        if (guest.active) { guest.requireSignIn("directory"); return; }
        setNavOpen(false);
        if (isNarrowViewport()) setInspectorOpen(false);
        setView("directory");
      }}
      onOpenNotifications={() => {
        setNavOpen(false);
        if (isNarrowViewport()) setInspectorOpen(false);
        setView("notifications");
        void notifications.refresh();
      }}
      onOpenMemory={() => {
        setNavOpen(false);
        if (isNarrowViewport()) setInspectorOpen(false);
        setView("memory");
      }}
      onOpenBudgets={() => {
        setNavOpen(false);
        if (isNarrowViewport()) setInspectorOpen(false);
        setView("budgets");
      }}
      // The private handle lives in Settings, not the sidebar (manual test A1).
      onOpenOperator={() => {
        if (!isOperator) return;
        setNavOpen(false);
        if (isNarrowViewport()) setInspectorOpen(false);
        setView("operator");
      }}
      onSwitchRole={chooseRole}
      onLanguageChosen={guest.active ? undefined : (code) => {
        void api.setAccountLanguage(code).then(setAccount).catch(() => undefined);
      }}
      guestCard={guest.active ? (
        <section className="sidebar-section guest-card" aria-label={t("guest.saveChats")}>
          <h2 className="sidebar-heading">{t("guest.saveChats")}</h2>
          {/* The 24-hour rule applies only to guest chats, which exist only once one has started. */}
          <p>{t("guest.saveChatsBody")}{guest.started && ` ${t("guest.deletedAfter")}`}</p>
          <button type="button" className="primary" onClick={() => guest.openAuth("sign_in")}>{t("common.signIn")}</button>
        </section>
      ) : undefined}
      agentName={chosenAgentName(agent?.display_name) ?? undefined}
      coverage={coverage ? { jurisdictions: coverage.jurisdictions, note: coverage.note } : null}
      onOpenSettings={() => { setNavOpen(false); setAppSettingsOpen(true); }}
    />
    {lookOpen && agent && (
      <AgentLookDialog name={agentName} inSentence={agentMid} current={look} onSave={saveLook}
        onClose={() => setLookOpen(false)} />
    )}
    {appSettingsOpen && (
      <SettingsDialog agentName={agent?.display_name ?? null} look={look}
        onChangeLook={agent ? () => { setAppSettingsOpen(false); setLookOpen(true); } : undefined}
        onRenameAgent={agent && !guest.active ? async (name) => { setAgent(await api.setAgentName(name)); } : undefined}
        handle={guest.active ? null : account?.handle}
        onOpenHandle={() => {
          setAppSettingsOpen(false);
          setNavOpen(false);
          if (isNarrowViewport()) setInspectorOpen(false);
          setView("handle");
        }}
        onLanguageChosen={guest.active ? undefined : (code) => {
          void api.setAccountLanguage(code).then(setAccount).catch(() => undefined);
        }}
        onClose={() => setAppSettingsOpen(false)} />
    )}
  </>);
  const mobileBar = (
    <header className="mobile-bar">
      <button className="icon-btn" aria-label={t("nav.openMenu")} aria-expanded={navOpen} aria-controls="app-sidebar"
        onClick={() => setNavOpen(true)}>
        <Menu size={20} aria-hidden="true" />
      </button>
      <BrandMark />
      {guest.active
        ? <span className="mobile-bar-actions">
          <LanguagePicker compact />
          <button className="secondary" onClick={() => guest.openAuth("sign_in")}>{t("common.signIn")}</button>
        </span>
        : <button className="icon-btn" aria-label={t("nav.newChat")} onClick={newChat}>
          <SquarePen size={18} aria-hidden="true" />
        </button>}
    </header>
  );

  if (role === null && matters !== null && practice !== null && accountChecked) {
    return <Onboarding onChoose={chooseRole} />;
  }

  // Firm invitations for this account, on home and in the practice. Joining
  // opens the firm's team.
  const invitationPrompt = <InvitationPrompt linkedId={inviteLink} onJoined={(firm) => {
    notify({ tone: "success", message: firm ? `You've joined ${firm}.` : "You've joined the firm." });
    void loadPractice();
    openPractice("team");
  }} />;

  const practiceAppClass = sidebarCollapsed ? "app app-practice sidebar-collapsed" : "app app-practice";

  if (view === "practice") {
    return (
      <div className={practiceAppClass}>
        {mobileBar}
        {sidebar}
        <main className="practice">
          {invitationPrompt}
          <ProfessionalConsole tab={practiceTab} onTabChange={setPracticeTab} onChanged={loadPractice}
            sectionsInSidebar={role === "professional"} />
        </main>
      </div>
    );
  }

  if (view === "directory") {
    return (
      <div className={practiceAppClass}>
        {mobileBar}
        {sidebar}
        <main className="practice">
          <LawyerDirectory
            initialQuery={agentLink ?? undefined}
            matters={matters ?? []}
            currentMatterId={summary?.inquiry.id ?? null}
            onAsk={(target, matterId) => void askAgent(target, matterId)}
          />
        </main>
      </div>
    );
  }

  if (view === "memory") {
    return (
      <div className={practiceAppClass}>
        {mobileBar}
        {sidebar}
        <main className="practice">
          <MemoryPage matters={matters ?? []} />
        </main>
      </div>
    );
  }

  if (view === "budgets") {
    return (
      <div className={practiceAppClass}>
        {mobileBar}
        {sidebar}
        <main className="practice">
          <UsageBudgetsPanel scope="personal" showDetails={isOperator} />
        </main>
      </div>
    );
  }

  if (view === "handle") {
    return (
      <div className={practiceAppClass}>
        {mobileBar}
        {sidebar}
        <main className="practice">
          <HandlePage account={account} loading={!accountChecked} onChanged={setAccount} />
        </main>
      </div>
    );
  }

  if (view === "operator" && isOperator) {
    return (
      <div className={practiceAppClass}>
        {mobileBar}
        {sidebar}
        <main className="practice">
          <OperatorConsole />
        </main>
      </div>
    );
  }

  if (view === "notifications") {
    return (
      <div className={practiceAppClass}>
        {mobileBar}
        {sidebar}
        <main className="practice">
          <NotificationsPanel
            notifications={notifications.notifications}
            unreadCount={notifications.unreadCount}
            loading={notifications.loading}
            error={notifications.error}
            onRefresh={() => void notifications.refresh()}
            onSignIn={guest.active ? () => guest.openAuth("sign_in") : undefined}
            onMarkRead={(id) => void notifications.markRead(id)}
            onOpenNotice={openNotificationTarget}
            matterName={(id) => {
              const m = matters?.find((item) => item.id === id);
              return m ? matterTitle(m) : null;
            }}
          />
        </main>
      </div>
    );
  }

  const appClass = [
    "app",
    !summary && "app-home",
    sidebarCollapsed && "sidebar-collapsed",
    summary && (reading ? "reading-open" : inspectorOpen && !guest.active ? "inspector-open" : "inspector-collapsed"),
  ].filter(Boolean).join(" ");
  const inspectorBadgeCount = (summary?.open_questions.length ?? 0) + notifications.unreadCount;

  return (
    <DocumentPaneContext.Provider value={summary ? openDocument : null}>
    <div className={appClass} style={reading ? { "--reading-width": `${readingWidth}px` } as React.CSSProperties : undefined}>
      {mobileBar}
      {sidebar}
      <main className="matter" {...fileDrop.handlers}>
        {fileDrop.dragging && <DropOverlay
          title={summary ? "Drop to add to this chat" : "Drop to start a chat with these files"}
          hint={ACCEPTED_DOCUMENT_HINT} area={fileDrop.area} />}
        {loadingMatter ? <p role="status">{t("home.loading")}</p> : !summary ? (
          <div className="chat-home">
            {!guest.active && invitationPrompt}
            <h1>{t("home.title")}</h1>
            {guest.active && guestChatOff && (
              <div className="guest-needs-account" role="note">
                <p>{t("guest.needsAccount")}</p>
                <button type="button" className="secondary" onClick={() => guest.openAuth("sign_in")}>
                  {t("common.signIn")}</button>
              </div>
            )}
            <Composer
              size="lg"
              value={input}
              onChange={setInput}
              onSend={() => void send()}
              onAttach={attach}
              accept={ACCEPTED_DOCUMENT_TYPES}
              attachHint={ACCEPTED_DOCUMENT_HINT}
              disabled={busy}
              label={t("composer.label")}
              placeholder={t("composer.placeholderHome")}
              hint={composerHint}
              tools={privacyChip}
              autoFocus
            />
            <div className="starters" aria-label={t("home.examples")}>
              {STARTERS.map((key) => (
                <button key={key} className="starter" onClick={() => setInput(t(key))}>{t(key)}</button>
              ))}
            </div>
            {pendingRecipient && <div className="home-notice" role="status">
              <Avatar kind="agent" name={pendingRecipient.display_name} seed={pendingRecipient.agent_id} size="sm" />
              <p>Tell your agent what your matter is about first. Once its jurisdiction is confirmed,
                {" "}{pendingRecipient.display_name} will be ready to contact, and you'll approve what is shared.</p>
              <button className="link-btn" onClick={() => setPendingRecipient(null)}>Dismiss</button>
            </div>}
            {uploads.length > 0 && <p className="muted small" role="status">Adding {uploads.map((u) => u.name).join(", ")}…</p>}
            <p className="chat-home-note">
              {t("home.note")}
            </p>
            <nav className="chat-home-links" aria-label={t("home.policies")}>
              {/* A new tab, so what someone has typed stays in the box (G3). */}
              <a href="/privacy-policy/" target="_blank" rel="noopener">{t("home.privacy")}</a>
              <a href="/terms-of-service/" target="_blank" rel="noopener">{t("home.terms")}</a>
            </nav>
            {!guest.active && matters && agent && (() => {
              const unplaced = matters.find((m) => !m.jurisdiction);
              return <SetupChecklist title="Get started" steps={[
                { id: "describe", label: `Tell ${agentMid} what happened`, done: matters.length > 0,
                  onStart: () => document.querySelector<HTMLTextAreaElement>(".chat-home .composer-input")?.focus() },
                { id: "jurisdiction", label: "Confirm where it's happening", done: matters.some((m) => m.jurisdiction),
                  onStart: unplaced ? () => void openMatter(unplaced.id) : undefined,
                  waiting: "After your first message" },
                { id: "look", label: `Choose how ${agentMid} looks`, done: Boolean(agent.appearance),
                  onStart: () => setLookOpen(true) },
              ]} />;
            })()}
          </div>
        ) : (
          <>
            <header className="chat-header">
              <div className="chat-header-text">
                <ChatTitle key={summary.inquiry.id} title={openTitle} chosen={summary.inquiry.title}
                  onRename={guest.active ? undefined : (name) => renameChat(summary.inquiry.id, name)} />
                <p className="chat-meta">
                  {summary.inquiry.jurisdiction ?? "Jurisdiction not confirmed yet"}
                  {documents.length > 0 && <> · <FileText size={13} aria-hidden="true" /> {documents.length} {documents.length === 1 ? "document" : "documents"}</>}
                </p>
              </div>
              <div className="chat-header-actions">
                {guest.active && (
                  <button className="secondary" onClick={() => guest.requireSignIn("save_chat")}>
                    <Lock size={16} aria-hidden="true" /> Save chat
                  </button>
                )}
                {!guest.active && !needsJurisdiction && !registry && !preview && (
                  <button className="secondary" onClick={() => void openRecipientPicker()}>
                    <UserSearch size={16} aria-hidden="true" /> Contact a lawyer
                  </button>
                )}
                <button className="icon-btn" aria-label="Refresh conversation" title="Refresh conversation"
                  onClick={() => openMatter(summary.inquiry.id)}>
                  <RefreshCw size={16} aria-hidden="true" />
                </button>
                {!guest.active && <button className="secondary chat-settings-toggle" title={t("matters.chatSettingsTitle")}
                  aria-haspopup="dialog" onClick={() => setSettingsOpen(true)}>
                  <Settings2 size={16} aria-hidden="true" />
                  <span className="header-btn-label">{t("matters.chatSettings")}</span>
                </button>}
                {!guest.active && <button
                  type="button"
                  className="secondary inspector-toggle"
                  aria-expanded={inspectorOpen && !reading}
                  aria-controls="matter-inspector"
                  title="Show or hide details (⌘. or Ctrl+.)"
                  onClick={() => {
                    // With a document open, the inspector comes back in its place.
                    if (reading) { setReading(null); setInspectorOpen(true); }
                    else setInspectorOpen((open) => !open);
                  }}
                >
                  <PanelRight size={16} aria-hidden="true" /> Details
                  {inspectorBadgeCount > 0 && (
                    <span className="tab-count" aria-label={`${inspectorBadgeCount} items to review`}>
                      {inspectorBadgeCount}
                    </span>
                  )}
                </button>}
              </div>
            </header>
            <div className="timeline-shell" ref={timelineShellRef}>
              <TranslationContext.Provider value={{
                matterId: summary.inquiry.id,
                languages: account?.chat_languages ?? [],
                enabled: !guest.active,
                // Your agent can only be replying in its one chat-ready language;
                // with more, it follows what you write, so its language isn't known.
                agentLanguage: (account?.chat_languages ?? []).length === 1
                  ? account!.chat_languages![0] : null,
                autoPeers: false,
              }}>
                <MatterTimeline
                  items={items}
                  agentName={agentName}
                  onReply={guest.active ? undefined : (agentId, name) => openLawyer(agentId, name, "chat")}
                  onResearch={guest.active || busy ? undefined : (question) => void startResearch(question)}
                  researchBusy={researching}
                  onRetryReply={busy ? undefined : () => void retryReply()}
                  retryBusy={retrying}
                  working={presence === "working" || conversation.pending?.state === "running" ||
                    conversation.pending?.state === "queued"
                    ? `${agentName} is preparing a response`
                    : null}
                />
              </TranslationContext.Provider>
              {hasNewActivity && (
                <button
                  type="button"
                  className="new-activity-pill"
                  onClick={jumpToLatest}
                  aria-label="Jump to new activity"
                >
                  <ArrowDown size={14} aria-hidden="true" /> New activity
                </button>
              )}
            </div>
            {needsJurisdiction && !summary.open_questions.some((f) => f.key === "jurisdiction") && <JurisdictionConfirmation
              key={summary.inquiry.id}
              candidates={[]}
              onConfirm={confirmFact}
              onReject={rejectFact}
              agentName={agentMid}
              covered={coverage?.jurisdictions ?? []}
              onSuggest={setInput}
            />}
            {registry || preview ? (
              <ContactStepper
                matches={registry ?? []}
                selected={selected}
                onToggleRecipient={toggleRecipient}
                onChooseRecipients={() => void buildPreview()}
                onChangeRecipients={() => setPreview(null)}
                preview={preview}
                sharedKeys={sharedKeys}
                onToggleFact={toggleFact}
                candidateFacts={summary.open_questions.map((f) => ({ key: f.key, value: f.value }))}
                goal={goalInput}
                question={questionInput}
                onGoalChange={setGoalInput}
                onQuestionChange={setQuestionInput}
                onConfirm={confirmAndSend}
                onFindLawyer={() => setView("directory")}
                onCancel={() => {
                  resetContactFlow();
                  setPresence("idle");
                }}
                busy={presence === "working"}
                preparing={presence === "thinking"}
              />
            ) : (
              <div className="composer">
                <FactCheckCard
                  key={summary.inquiry.id}
                  facts={summary.open_questions}
                  agentName={agentName}
                  onConfirm={confirmFact}
                  onReject={rejectFact}
                  onCorrect={correctSuggestion}
                  matterId={summary.inquiry.id}
                  onReview={guest.active ? undefined : () => { setInspectorTab("facts"); setInspectorOpen(true); }}
                />
                {conversation.pending && <div className="composer-status" role="status" aria-live="polite">
                  <p>{conversation.pending.state === "paused" ? t("chat.paused") :
                    conversation.pending.state === "running" ? t("chat.preparing") : t("chat.waiting")}</p>
                  <button className="link-btn" onClick={() => conversation.control(
                    conversation.pending?.state === "paused" ? "resume" : "pause"
                  ).catch((e) => setError(friendlyError(e)))}>
                    {conversation.pending.state === "paused" ? t("chat.resume") : t("chat.pause")}
                  </button>
                  <button className="link-btn" onClick={() => conversation.control("cancel").catch((e) => setError(friendlyError(e)))}>
                    {t("chat.cancel")}
                  </button>
                </div>}
                {/* Try Again sits under the message that had no reply (one button, not two). */}
                {failedReply && !busy && <div className="composer-status" role="status">
                  <p>{t("chat.failed")}</p>
                </div>}
                {conversation.error && <div className="composer-status" role="alert">
                  <p>{t("chat.statusError")}</p>
                  <button className="link-btn" onClick={conversation.refresh}>{t("common.checkAgain")}</button>
                </div>}
                {guest.active && (signInNeeded || guest.repliesLeft === 0) ? (
                  <SignInCard reason={signInNeeded ?? "free_replies_used"} onSignIn={() => guest.openAuth("sign_in")} />
                ) : guest.active && guest.repliesLeft !== null && (
                  <p className="guest-allowance" role="status">
                    {t("chat.freeRepliesLeft", { count: guest.repliesLeft })}
                    {" "}<button className="link-btn" onClick={() => guest.requireSignIn("save_chat")}>{t("chat.keepGoing")}</button>
                  </p>
                )}
                <Composer
                  value={input}
                  onChange={setInput}
                  onSend={() => void send()}
                  onAttach={attach}
                  accept={ACCEPTED_DOCUMENT_TYPES}
                  attachHint={ACCEPTED_DOCUMENT_HINT}
                  disabled={busy}
                  label={t("composer.label")}
                  placeholder={t("composer.placeholderChat", { agent: agentMid })}
                  hint={composerHint}
                  tools={chatTools}
                />
                {needsJurisdiction && (
                  <p className="muted small">
                    {t("chat.confirmJurisdictionFirst")}
                  </p>
                )}
              </div>
            )}
          </>
        )}
      </main>
      {summary && reading && (
        <TranslationContext.Provider value={{
          matterId: summary.inquiry.id,
          languages: account?.chat_languages ?? [],
          enabled: !guest.active,
          agentLanguage: (account?.chat_languages ?? []).length === 1
            ? account!.chat_languages![0] : null,
          autoPeers: false,
        }}>
          <DocumentPane
            matterId={summary.inquiry.id}
            target={reading}
            width={readingWidth}
            onResize={(px) => { setReadingWidth(px); saveReadingWidth(px); }}
            onClose={() => setReading(null)}
          />
        </TranslationContext.Provider>
      )}
      {summary && !reading && !guest.active && (
        <TranslationContext.Provider value={{
          matterId: summary.inquiry.id,
          languages: account?.chat_languages ?? [],
          enabled: !guest.active,
          agentLanguage: (account?.chat_languages ?? []).length === 1
            ? account!.chat_languages![0] : null,
          autoPeers: false,
        }}>
          <MatterInspector
            open={inspectorOpen}
            onClose={() => setInspectorOpen(false)}
            activeTab={inspectorTab}
            onTabChange={setInspectorTab}
            matterId={summary.inquiry.id}
            defaultJurisdiction={summary.inquiry.jurisdiction}
            defaultTopic={summary.inquiry.topic}
            facts={{
              confirmed: summary.confirmed_facts,
              candidates: summary.open_questions,
              notice: factNotice,
              error,
              onConfirm: confirmFact,
              onReject: rejectFact,
              onCorrect: correctFact,
            }}
            docs={{
              documents,
              uploads,
              onChanged: () => void loadDocuments(summary.inquiry.id),
              onAttach: addFiles,
            }}
            sharing={{
              version: disclosureVersion,
              onSent: () => refreshMatter(summary.inquiry.id),
            }}
            notices={{
              notifications: notifications.notifications,
              unreadCount: notifications.unreadCount,
              loading: notifications.loading,
              error: notifications.error,
              onRefresh: () => void notifications.refresh(),
              onMarkRead: (id) => void notifications.markRead(id),
              onOpenNotice: openNotificationTarget,
            }}
            timelineItems={items}
            lawyers={{ jurisdictionConfirmed: !needsJurisdiction, onContact: contactFromLawyers, focus: lawyerFocus }}
          />
        </TranslationContext.Provider>
      )}
      {summary && settingsOpen && (
        <ChatSettingsDialog
          matterId={summary.inquiry.id}
          title={openTitle}
          agentName={agentMid}
          onClose={() => setSettingsOpen(false)}
          onDeleted={() => {
            newChat();
            void reloadMatters();
          }}
        />
      )}
    </div>
    </DocumentPaneContext.Provider>
  );
}
