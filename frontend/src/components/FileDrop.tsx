// Dropping files anywhere on the chat or the home screen adds them, the same
// way the paperclip does. While files are dragged over, a quiet overlay says
// where they will go and what is accepted. The paperclip stays the keyboard
// and screen-reader way in, so the overlay itself is hidden from them.
import { useEffect, useRef, useState, type CSSProperties, type DragEvent } from "react";
import { FileUp } from "lucide-react";

function carriesFiles(e: { dataTransfer: DataTransfer | null }): boolean {
  return Array.from(e.dataTransfer?.types ?? []).includes("Files");
}

export function useFileDrop(enabled: boolean, onFiles: (files: File[]) => void) {
  const [dragging, setDragging] = useState(false);
  // Where the drop target sits on screen. The overlay is placed over it with
  // fixed coordinates, so it covers what is visible even when the target has
  // scrolled (the home screen scrolls inside its own column).
  const [area, setArea] = useState<CSSProperties | null>(null);
  // dragenter/dragleave fire for every child crossed, so count them.
  const depth = useRef(0);
  const latest = useRef(onFiles);
  latest.current = onFiles;

  useEffect(() => {
    if (enabled) return;
    depth.current = 0;
    setDragging(false);
  }, [enabled]);

  // A file dropped just outside the target would otherwise make the browser
  // leave the app and open the file.
  useEffect(() => {
    if (!enabled) return;
    const block = (e: globalThis.DragEvent) => { if (carriesFiles(e)) e.preventDefault(); };
    window.addEventListener("dragover", block);
    window.addEventListener("drop", block);
    return () => {
      window.removeEventListener("dragover", block);
      window.removeEventListener("drop", block);
    };
  }, [enabled]);

  const handlers = enabled ? {
    onDragEnter: (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      depth.current += 1;
      if (!dragging) {
        const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
        setArea({ top: r.top, left: r.left, width: r.width, height: r.height });
      }
      setDragging(true);
    },
    onDragOver: (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
    },
    onDragLeave: (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setDragging(false);
    },
    onDrop: (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      depth.current = 0;
      setDragging(false);
      const files = Array.from(e.dataTransfer.files);
      if (files.length) latest.current(files);
    },
  } : {};

  return { dragging: enabled && dragging, area, handlers };
}

export function DropOverlay({ title, hint, area }: { title: string; hint: string; area?: CSSProperties | null }) {
  return (
    <div className="drop-overlay" aria-hidden="true" style={area ?? undefined}>
      <div className="drop-overlay-card">
        <FileUp size={24} strokeWidth={1.75} />
        <p className="drop-overlay-title">{title}</p>
        <p className="drop-overlay-hint">{hint}</p>
      </div>
    </div>
  );
}
