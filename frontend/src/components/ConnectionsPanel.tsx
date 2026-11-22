import { friendlyError } from "../lib/errors";
import { useEffect, useRef, useState } from "react";
import { Avatar } from "./Avatar";
import { Skeleton } from "./Skeleton";
import {
  api, ApiError, type ConnectionAction, type ConnectionDirectoryItem,
  type NetworkingProfile, type ProfessionalConnection,
} from "../lib/api";

export function ConnectionsPanel() {
  const [profiles, setProfiles] = useState<NetworkingProfile[]>([]);
  const [profileId, setProfileId] = useState("");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [connections, setConnections] = useState<ProfessionalConnection[]>([]);
  const [directory, setDirectory] = useState<ConnectionDirectoryItem[]>([]);
  const [before, setBefore] = useState<string | null>(null);
  const [after, setAfter] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const [pending, setPending] = useState<ConnectionAction | null>(null);
  const [error, setError] = useState<string | null>(null);
  const generation = useRef(0);
  const profileReads = useRef(0);
  const mounted = useRef(true);
  const inFlight = useRef(false);
  const currentCommand = useRef<ConnectionAction | null>(null);
  const target = profileId + "\0" + query;
  const selected = useRef(target);
  selected.current = target;

  useEffect(() => {
    let active = true;
    const run = ++profileReads.current;
    mounted.current = true;
    api.networkingProfiles().then((items) => {
      if (!active || !mounted.current || run !== profileReads.current) return;
      setProfiles(items); setProfileId(items[0]?.id ?? "");
      if (!items.length) setBusy(false);
    }).catch((e) => { if (active && mounted.current) { setError(friendlyError(e)); setBusy(false); } });
    return () => {
      active = false; mounted.current = false; generation.current++; profileReads.current++;
    };
  }, []);

  async function load(kind?: "connections" | "directory") {
    const run = ++generation.current;
    setBusy(true);
    try {
      const [relationships, people] = await Promise.all([
        kind === "directory" ? null : api.connections(profileId,
          kind === "connections" ? before ?? undefined : undefined),
        kind === "connections" ? null : api.connectionDirectory(profileId, query,
          kind === "directory" ? after ?? undefined : undefined),
      ]);
      if (!mounted.current || run !== generation.current || selected.current !== target) return;
      if (relationships) {
        setConnections((old) => kind === "connections"
          ? [...old.filter((c) => !relationships.connections.some((r) => r.id === c.id)), ...relationships.connections]
          : relationships.connections);
        setBefore(relationships.before);
      }
      if (people) {
        setDirectory((old) => kind === "directory"
          ? [...old.filter((p) => !people.profiles.some((r) => r.id === p.id)), ...people.profiles]
          : people.profiles);
        setAfter(people.after);
      }
    } catch (e) {
      if (mounted.current && run === generation.current && selected.current === target) {
        setConnections([]); setDirectory([]); setBefore(null); setAfter(null); setError(friendlyError(e));
      }
    } finally {
      if (mounted.current && run === generation.current) setBusy(false);
    }
  }

  useEffect(() => {
    generation.current++; setConnections([]); setDirectory([]); setBefore(null); setAfter(null);
    if (profileId) { setError(null); void load(); }
  }, [profileId, query]);

  async function refreshProfiles() {
    if (inFlight.current || currentCommand.current) return;
    const run = ++profileReads.current;
    setBusy(true); setError(null);
    try {
      const items = await api.networkingProfiles();
      if (!mounted.current || run !== profileReads.current) return;
      setProfiles(items);
      const next = items.some((p) => p.id === profileId) ? profileId : items[0]?.id ?? "";
      setProfileId(next);
      if (next && next === profileId) await load();
      else if (!next) {
        generation.current++; setConnections([]); setDirectory([]);
        setBefore(null); setAfter(null); setBusy(false);
      }
    } catch (e) {
      if (mounted.current && run === profileReads.current) { setError(friendlyError(e)); setBusy(false); }
    }
  }

  async function act(peerId: string, action: ConnectionAction["action"], relation?: ProfessionalConnection) {
    if (inFlight.current || selected.current !== target) return;
    inFlight.current = true; setBusy(true); setError(null);
    const command = currentCommand.current ?? {
      operation_id: crypto.randomUUID(), actor_profile_id: profileId, peer_profile_id: peerId,
      action, expected_revision: relation?.revision ?? 0,
      connection_id: action !== "request" ? relation?.id : undefined,
    };
    currentCommand.current = command; setPending(command);
    try {
      await api.connectionAction(command);
      currentCommand.current = null;
      if (!mounted.current) return;
      setPending(null); await load();
    } catch (e) {
      if (!mounted.current) return;
      if (e instanceof ApiError && [400, 403, 404, 409, 422, 429].includes(e.status)) {
        currentCommand.current = null; setPending(null); await load();
      }
      setError(friendlyError(e));
    } finally { inFlight.current = false; if (mounted.current) setBusy(false); }
  }

  const locked = busy || pending !== null;
  return <section className="console-step" aria-label="Professional connections">
    <h2>Professional connections</h2>
    <p className="muted">Connections share professional relationship status only. The identities of people you act for,
      matters and documents need separate permissions. No messages or notifications are sent outside the app.</p>
    {error && <p className="error" role="alert">{error}</p>}
    {busy && !connections.length && !directory.length && !error
      ? <Skeleton label="Loading connection status" variant="cards" count={2} />
      : busy && <p className="muted small" role="status">Updating connection status…</p>}
    {!profiles.length && !busy && <p>No professional profiles are available for networking.</p>}
    <button className="link-btn" disabled={pending !== null}
      onClick={refreshProfiles}>Refresh professional profiles</button>
    {profiles.length > 0 && <>
      <label className="field-label" htmlFor="network-profile">Acting for</label>
      <select id="network-profile" value={profileId} disabled={pending !== null}
        onChange={(e) => setProfileId(e.target.value)}>
        {profiles.map((p) => <option key={p.id} value={p.id}>{p.display_name}</option>)}
      </select>
      {!profiles.find((p) => p.id === profileId)?.available && <p className="muted">
        Publish and verify this profile before inviting or accepting connections.
      </p>}
      {pending && <button className="primary" disabled={busy}
        onClick={() => act(pending.peer_profile_id, pending.action)}>Retry pending action</button>}
      <h3>Invitations and connections</h3>
      {!connections.length && !busy && <p>No invitations or connections.</p>}
      {connections.map((c) => <article className="review-card" key={c.id}>
        <div className="review-card-head">
          <Avatar kind="person" name={c.peer_display_name} seed={c.peer_profile_id} size="sm" />
          <strong>{c.peer_display_name}</strong>
        </div>
        <p>{c.state === "pending" ? (c.direction === "incoming" ? "Incoming invitation" : "Invitation sent")
          : c.state === "accepted" ? "Connected" : c.state === "declined" ? "Invitation declined" : "Blocked"}</p>
        <div className="review-actions">
          {c.state === "pending" && c.direction === "incoming" && <>
            <button className="primary" disabled={locked || !c.can_respond}
              onClick={() => act(c.peer_profile_id, "accept", c)}>Accept</button>
            <button className="secondary" disabled={locked}
              onClick={() => act(c.peer_profile_id, "decline", c)}>Decline</button>
          </>}
          {c.can_request && <button className="secondary" disabled={locked}
            onClick={() => act(c.peer_profile_id, "request", c)}>Invite</button>}
          {!c.blocked_by_you && <button className="secondary danger" disabled={locked}
            onClick={() => act(c.peer_profile_id, "block", c)}>Block</button>}
        </div>
      </article>)}
      {before && <button className="link-btn" disabled={locked}
        onClick={() => load("connections")}>More connections</button>}
      <h3>Find a professional</h3>
      <form onSubmit={(e) => { e.preventDefault(); setQuery(search.trim()); }}>
        <label className="field-label" htmlFor="network-search">Professional name</label>
        <input id="network-search" value={search} maxLength={100} disabled={locked}
          onChange={(e) => setSearch(e.target.value)} />
        <button className="secondary" disabled={locked}>Search</button>
      </form>
      {directory.map((p) => <article className="review-card" key={p.id}>
        <div className="review-card-head">
          <Avatar kind="person" name={p.display_name} seed={p.id} size="sm" />
          <strong>{p.display_name}</strong>
        </div>
        <div className="review-actions">
          <button className="secondary" disabled={locked || !p.can_request}
            onClick={() => act(p.id, "request", p.connection ?? undefined)}>Invite</button>
          <button className="secondary danger" disabled={locked || !!p.connection?.blocked_by_you}
            onClick={() => act(p.id, "block", p.connection ?? undefined)}>Block</button>
        </div>
      </article>)}
      {after && <button className="link-btn" disabled={locked}
        onClick={() => load("directory")}>More professionals</button>}
      <button className="link-btn" disabled={locked} onClick={() => load()}>Refresh connections</button>
    </>}
  </section>;
}
