// Unified right-hand Matter Inspector drawer, five tabs on one row:
// Facts · Documents · Lawyers · Research · Activity.
// Lawyers holds working with a lawyer, what each can see (Sharing) and their
// invoices (Billing); Activity holds the feed and this chat's notices. A badge
// on a tab only ever means "this needs you". Collapsible on desktop (⌘. /
// Ctrl+.) and a slide-over sheet on mobile. Export, memory and deletion are
// actions on the chat, so they live in Chat settings, not here.
import React, { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import type { FactView, MatterDocument } from "../lib/api";
import type { SafeNotificationView } from "../lib/notifications";
import { ClientBillingPanel } from "./ClientBillingPanel";
import { ClientDisclosures } from "./Disclosures";
import { FactsPanel } from "./FactsPanel";
import { GroundedResearchPanel } from "./GroundedResearchPanel";
import { publicSourceCodesFor } from "../lib/publicSources";
import { LawyerWork } from "./LawyerWork";
import { MatterDocuments, type PendingUpload } from "./MatterDocuments";
import { messageTime, type TimelineItem } from "./MatterTimeline";
import { MessageContent } from "./MessageContent";
import { NotificationsPanel } from "./NotificationsPanel";
import { ClientReferralsPanel } from "./ReferralsPanel";
import { SourcedResearchPanel } from "./SourcedResearchPanel";
import "../styles/ux-inspector.css";

// Where the inspector can open. The five sections are tabs; "billing" and
// "sharing" open a part of Lawyers, and "notices" a part of Activity, so links
// from notifications land in the right place.
export type InspectorTab =
  | "facts"
  | "docs"
  | "research"
  | "lawyers"
  | "billing"
  | "sharing"
  | "notices"
  | "activity";
export type InspectorSection = "facts" | "docs" | "lawyers" | "research" | "activity";

export function sectionOf(tab: InspectorTab): InspectorSection {
  if (tab === "billing" || tab === "sharing") return "lawyers";
  if (tab === "notices") return "activity";
  return tab;
}
export type ActivityFilter = "all" | "security" | "firms";
export type ActivityCategory = "security" | "firms" | "matter";
export type ResearchViewFilter = "all" | "sourced" | "grounded";

const RESEARCH_VIEWS: { id: ResearchViewFilter; label: string }[] = [
  { id: "all", label: "Everything" },
  { id: "sourced", label: "Official law" },
  { id: "grounded", label: "Other public sources" },
];

export interface ActivityEntry {
  id: string;
  category: ActivityCategory;
  categoryLabel: string;
  title: string;
  detail: string;
  at?: string | null;
}

const SECURITY_PATTERN =
  /\b(conflict|screen(?:ing|ed)?|consent|approv(?:e|ed|al)|withdraw(?:n)?|revok(?:e|ed|ing)|disclos(?:e|ed|ure)|invalidat(?:e|ed)|privacy|security|held|review(?:ed|ing)?|authority|permission)\b/i;
const FIRMS_PATTERN =
  /\b(firm|lawyer|solicitor|counsel|peer|practice|sent|waiting|declin(?:e|ed)|request(?:ed)?|professional|agent)\b/i;

export function classifyActivityItem(item: TimelineItem): ActivityCategory {
  if (item.kind === "consent" || item.kind === "review") return "security";
  if (item.kind === "peer") return "firms";
  if (item.kind === "system") {
    if (SECURITY_PATTERN.test(item.text)) return "security";
    if (item.actor?.kind === "agent" || FIRMS_PATTERN.test(item.text)) return "firms";
    return "matter";
  }
  return "matter";
}

function categoryLabel(category: ActivityCategory): string {
  switch (category) {
    case "security":
      return "Security";
    case "firms":
      return "Firms";
    default:
      return "Matter";
  }
}

function entryTitle(item: TimelineItem): string {
  switch (item.kind) {
    case "user":
      return "You";
    case "agent":
      return "Your agent";
    case "consent":
      return "Sharing permission";
    case "review":
      return `Review · ${item.reviewer}`;
    case "peer":
      return `${item.sender} · ${item.ownerDisplayName}`;
    case "system":
      return item.actor?.name ?? "Matter update";
  }
}

export function buildActivityEntries(items: TimelineItem[]): ActivityEntry[] {
  return items
    .map((item, index) => {
      const category = classifyActivityItem(item);
      return {
        id: `${item.kind}-${index}-${item.at ?? "no-time"}`,
        category,
        categoryLabel: categoryLabel(category),
        title: entryTitle(item),
        detail: item.text,
        at: item.at ?? null,
      };
    })
    .reverse();
}

export function filterActivityItems(
  items: TimelineItem[],
  filter: ActivityFilter,
): ActivityEntry[] {
  const entries = buildActivityEntries(items);
  if (filter === "all") return entries;
  return entries.filter((entry) => entry.category === filter);
}

export function isNearBottom(
  scrollTop: number,
  clientHeight: number,
  scrollHeight: number,
  threshold = 80,
): boolean {
  return scrollHeight - scrollTop - clientHeight <= threshold;
}

export function matchWorkspaceShortcut(event: {
  key: string;
  metaKey?: boolean;
  ctrlKey?: boolean;
  altKey?: boolean;
  target?: EventTarget | null;
}): "toggle-inspector" | "toggle-sidebar" | null {
  if (!(event.metaKey || event.ctrlKey) || event.altKey) return null;
  const target = event.target as { tagName?: string; isContentEditable?: boolean } | null | undefined;
  if (target) {
    const tag = target.tagName?.toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable) {
      return null;
    }
  }
  if (event.key === ".") return "toggle-inspector";
  if (event.key === "\\") return "toggle-sidebar";
  return null;
}

const TABS: { id: InspectorSection; label: string }[] = [
  { id: "facts", label: "Facts" },
  { id: "docs", label: "Documents" },
  { id: "lawyers", label: "Lawyers" },
  { id: "research", label: "Research" },
  { id: "activity", label: "Activity" },
];

const LAWYER_VIEWS: { id: "lawyers" | "sharing" | "billing"; label: string }[] = [
  { id: "lawyers", label: "Your lawyers" },
  { id: "sharing", label: "Sharing" },
  { id: "billing", label: "Billing" },
];

const ACTIVITY_FILTERS: { id: ActivityFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "security", label: "Security" },
  { id: "firms", label: "Firms" },
];

export interface MatterInspectorProps {
  open: boolean;
  onClose: () => void;
  activeTab: InspectorTab;
  onTabChange: (tab: InspectorTab) => void;
  matterId: string;
  defaultJurisdiction?: string | null;
  defaultTopic?: string | null;
  facts: {
    confirmed: FactView[];
    candidates: FactView[];
    notice: string | null;
    error?: string | null;
    onConfirm: (fact: FactView) => Promise<void>;
    onReject: (fact: FactView) => Promise<void>;
    onCorrect: (fact: FactView, newValue: string) => Promise<void>;
  };
  docs: {
    documents: MatterDocument[];
    uploads: PendingUpload[];
    onChanged: () => void;
    onAttach?: (files: File[]) => void;
  };
  sharing: {
    version: number;
    onSent: () => Promise<void>;
  };
  notices: {
    notifications: SafeNotificationView[];
    unreadCount: number;
    loading: boolean;
    error: string | null;
    onRefresh: () => void;
    onMarkRead: (id: string) => void;
    onOpenNotice: (notice: SafeNotificationView) => void;
  };
  timelineItems: TimelineItem[];
  // Working with one lawyer: conflict check, files, direct chat, consultation.
  lawyers?: {
    jurisdictionConfirmed: boolean;
    onContact?: (agentId: string) => void;
    focus?: { agentId: string; name?: string; step: "check" | "chat"; n: number } | null;
  };
}

export function MatterInspector({
  open,
  onClose,
  activeTab,
  onTabChange,
  matterId,
  defaultJurisdiction,
  defaultTopic,
  facts,
  docs,
  sharing,
  notices,
  timelineItems,
  lawyers,
}: MatterInspectorProps) {
  const [activityFilter, setActivityFilter] = useState<ActivityFilter>("all");
  const [researchView, setResearchView] = useState<ResearchViewFilter>("all");
  const panelRef = useRef<HTMLElement | null>(null);
  const sheet = useNarrowViewport();

  useEffect(() => {
    if (!open || typeof window === "undefined") return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  // On phones the inspector covers the conversation, so it behaves as a modal
  // sheet: focus moves in when it opens and returns to the opener when it closes.
  useEffect(() => {
    if (!open || !sheet || typeof document === "undefined") return;
    const opener = document.activeElement as HTMLElement | null;
    panelRef.current?.querySelector<HTMLElement>(".inspector-close")?.focus();
    return () => opener?.focus?.();
  }, [open, sheet]);

  function trapFocus(e: React.KeyboardEvent) {
    if (!sheet || e.key !== "Tab" || !panelRef.current) return;
    const focusable = Array.from(panelRef.current.querySelectorAll<HTMLElement>(
      "button:not([disabled]), a[href], select:not([disabled]), input:not([disabled]), textarea:not([disabled]), summary, [tabindex='0']"))
      .filter((el) => el.offsetParent !== null);
    if (focusable.length === 0) return;
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  if (!open) return null;

  const section = sectionOf(activeTab);
  // Only what needs you: details to confirm, and notices you haven't read.
  // (A count of documents is a list, not a task, so Documents has no badge.)
  const badges: Partial<Record<InspectorSection, number>> = {
    facts: facts.candidates.length,
    activity: notices.unreadCount,
  };

  const filteredActivity = filterActivityItems(timelineItems, activityFilter);
  // Public law websites are offered only when they cover the matter's place.
  const showPublicSources = publicSourceCodesFor(defaultJurisdiction).length > 0;

  function handleTabKeyDown(e: React.KeyboardEvent, index: number) {
    const to = e.key === "ArrowRight" ? (index + 1) % TABS.length
      : e.key === "ArrowLeft" ? (index - 1 + TABS.length) % TABS.length
        : e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1 : null;
    if (to === null) return;
    e.preventDefault();
    onTabChange(TABS[to].id);
    panelRef.current?.querySelector<HTMLElement>(`#inspector-tab-${TABS[to].id}`)?.focus();
  }

  return (
    <>
      <div
        className="inspector-backdrop"
        aria-hidden="true"
        onClick={onClose}
      />
      <aside
        id="matter-inspector"
        ref={panelRef}
        className="matter-inspector open"
        aria-label="Details"
        onKeyDown={trapFocus}
        {...(sheet ? { role: "dialog", "aria-modal": true } : {})}
      >
        <header className="inspector-header">
          <div className="inspector-title-group">
            {/* ⌘. or Ctrl+. still opens and closes it; the shortcut is in the toggle's tooltip. */}
            <h2 className="inspector-title">Details</h2>
          </div>
          <button
            type="button"
            className="icon-btn inspector-close"
            aria-label="Close details"
            title="Close details (⌘. or Ctrl+.)"
            onClick={onClose}
          >
            <X size={16} aria-hidden="true" />
          </button>
        </header>

        <div className="inspector-tabs" role="tablist" aria-label="Details sections">
          {TABS.map((tab, index) => {
            const count = badges[tab.id] ?? 0;
            const selected = section === tab.id;
            return (
              <button
                key={tab.id}
                id={`inspector-tab-${tab.id}`}
                type="button"
                role="tab"
                className="inspector-tab"
                aria-selected={selected}
                aria-controls={`inspector-panel-${tab.id}`}
                tabIndex={selected ? 0 : -1}
                onClick={() => onTabChange(tab.id)}
                onKeyDown={(e) => handleTabKeyDown(e, index)}
              >
                <span>{tab.label}</span>
                {count > 0 && (
                  <span className="inspector-tab-badge" aria-label={`${count} need${count === 1 ? "s" : ""} you`}>
                    {count}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        <div className="inspector-body">
          {section === "facts" && (
            <div
              id="inspector-panel-facts"
              role="tabpanel"
              aria-labelledby="inspector-tab-facts"
              className="inspector-panel"
            >
              <FactsPanel
                confirmed={facts.confirmed}
                candidates={facts.candidates}
                notice={facts.notice}
                error={facts.error}
                onConfirm={facts.onConfirm}
                onReject={facts.onReject}
                onCorrect={facts.onCorrect}
              />
            </div>
          )}

          {section === "docs" && (
            <div
              id="inspector-panel-docs"
              role="tabpanel"
              aria-labelledby="inspector-tab-docs"
              className="inspector-panel"
            >
              <MatterDocuments
                matterId={matterId}
                documents={docs.documents}
                uploads={docs.uploads}
                onChanged={docs.onChanged}
                onAttach={docs.onAttach}
              />
            </div>
          )}

          {section === "research" && (
            <div
              id="inspector-panel-research"
              role="tabpanel"
              aria-labelledby="inspector-tab-research"
              className="inspector-panel"
            >
              {showPublicSources && (
                <div className="inspector-activity-filters" role="group" aria-label="Research source view">
                  {RESEARCH_VIEWS.map((mode) => (
                    <button
                      key={mode.id}
                      type="button"
                      className="inspector-filter-pill"
                      aria-pressed={researchView === mode.id}
                      onClick={() => setResearchView(mode.id)}
                    >
                      {mode.label}
                    </button>
                  ))}
                </div>
              )}

              {(!showPublicSources || researchView === "all" || researchView === "sourced") && (
                <section
                  aria-label="Answers from official law"
                  data-testid="inspector-sourced-research-section"
                >
                  <p className="inspector-section-note">
                    <strong>Answers from official law</strong>: every point quotes the exact law it
                    relies on, checked to be in force today.
                  </p>
                  <SourcedResearchPanel
                    key={`sourced-${matterId}`}
                    matterId={matterId}
                    defaultJurisdiction={defaultJurisdiction}
                    defaultTopic={defaultTopic}
                  />
                </section>
              )}

              {/* Other public sources cover a few places only (UK, EU, US): they
                  aren't offered on a matter elsewhere, such as Nigeria. */}
              {showPublicSources && (researchView === "all" || researchView === "grounded") && (
                <section
                  className={researchView === "all" ? "inspector-subsection" : undefined}
                  aria-label="Other public sources"
                  data-testid="inspector-grounded-research-section"
                >
                  <p className="inspector-section-note">
                    <strong>Other public sources</strong>: links to public law websites for{" "}
                    {defaultJurisdiction}, to help you get your bearings. They aren't checked and
                    aren't legal advice.
                  </p>
                  <GroundedResearchPanel
                    key={`grounded-${matterId}`}
                    matterId={matterId}
                    defaultJurisdiction={defaultJurisdiction}
                    defaultTopic={defaultTopic}
                  />
                </section>
              )}
            </div>
          )}

          {section === "lawyers" && (
            <div
              id="inspector-panel-lawyers"
              role="tabpanel"
              aria-labelledby="inspector-tab-lawyers"
              className="inspector-panel"
            >
              <div className="inspector-activity-filters" role="group" aria-label="Lawyers sections">
                {LAWYER_VIEWS.map((view) => (
                  <button
                    key={view.id}
                    type="button"
                    className="inspector-filter-pill"
                    aria-pressed={activeTab === view.id}
                    onClick={() => onTabChange(view.id)}
                  >
                    {view.label}
                  </button>
                ))}
              </div>
              {activeTab === "lawyers" && <>
                <LawyerWork
                  key={matterId}
                  matterId={matterId}
                  jurisdictionConfirmed={lawyers?.jurisdictionConfirmed ?? false}
                  confirmedFacts={facts.confirmed}
                  documents={docs.documents}
                  onContact={lawyers?.onContact}
                  focus={lawyers?.focus}
                />
                <div className="inspector-subsection" aria-label="Referrals">
                  <ClientReferralsPanel
                    key={`referrals-${matterId}`}
                    matterId={matterId}
                  />
                </div>
              </>}
              {activeTab === "sharing" && <>
                <p className="inspector-section-note">
                  What each lawyer can see: private requests, conflict checks and the permissions
                  you've given. Nothing is sent without your approval.
                </p>
                <ClientDisclosures
                  key={matterId}
                  matter={matterId}
                  version={sharing.version}
                  onSent={sharing.onSent}
                />
              </>}
              {activeTab === "billing" && (
                <ClientBillingPanel
                  key={matterId}
                  matterId={matterId}
                />
              )}
            </div>
          )}

          {section === "activity" && (
            <div
              id="inspector-panel-activity"
              role="tabpanel"
              aria-labelledby="inspector-tab-activity"
              className="inspector-panel"
            >
              <div className="inspector-activity-filters" role="group" aria-label="Filter matter activity">
                {ACTIVITY_FILTERS.map((filter) => (
                  <button
                    key={filter.id}
                    type="button"
                    className="inspector-filter-pill"
                    aria-pressed={activeTab === "activity" && activityFilter === filter.id}
                    onClick={() => { setActivityFilter(filter.id); onTabChange("activity"); }}
                  >
                    {filter.label}
                  </button>
                ))}
                <button
                  type="button"
                  className="inspector-filter-pill"
                  aria-pressed={activeTab === "notices"}
                  onClick={() => onTabChange("notices")}
                >
                  Notices
                  {notices.unreadCount > 0 && <span className="inspector-pill-count" aria-label={`${notices.unreadCount} unread`}>
                    {notices.unreadCount}
                  </span>}
                </button>
              </div>
              {activeTab === "notices" ? (
                <NotificationsPanel
                  notifications={notices.notifications}
                  unreadCount={notices.unreadCount}
                  loading={notices.loading}
                  error={notices.error}
                  onRefresh={notices.onRefresh}
                  onMarkRead={notices.onMarkRead}
                  onOpenNotice={notices.onOpenNotice}
                />
              ) : filteredActivity.length === 0 ? (
                <p className="inspector-empty">
                  {activityFilter === "all"
                    ? "No matter activity yet."
                    : `No ${activityFilter} activity recorded for this matter yet.`}
                </p>
              ) : (
                <ul className="inspector-activity-list" aria-label="Matter activity feed">
                  {filteredActivity.map((entry) => {
                    const time = messageTime(entry.at);
                    return (
                      <li key={entry.id} className="inspector-activity-item">
                        <div className="inspector-activity-meta">
                          <span className={`inspector-activity-tag inspector-activity-tag-${entry.category}`}>
                            {entry.categoryLabel}
                          </span>
                          {time && <time dateTime={entry.at ?? undefined}>{time}</time>}
                        </div>
                        <span className="inspector-activity-title">{entry.title}</span>
                        <div className="inspector-activity-detail">
                          <MessageContent text={entry.detail} />
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          )}
        </div>
      </aside>
    </>
  );
}

// Up to 1100px the panel slides over the chat (a full-screen sheet on phones),
// so it behaves as a modal there (ux-inspector.css).
const SHEET_QUERY = "(max-width: 1100px)";
function useNarrowViewport(): boolean {
  const query = () =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia(SHEET_QUERY)
      : null;
  const [narrow, setNarrow] = useState(() => query()?.matches ?? false);
  useEffect(() => {
    const mq = query();
    if (!mq) return;
    const onChange = () => setNarrow(mq.matches);
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, []);
  return narrow;
}
