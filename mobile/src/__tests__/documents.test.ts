// Tests for shared document helpers (idempotent upload, MIME validation,
// anchor segmentation) and the mobile document picker seam.
import type { DocumentTextAnchor, MatterDocument } from "@recourse/core/api";
import {
  createUploadIdempotencyKey,
  DOCUMENT_STATES,
  documentSizeLabel,
  documentTypeLabel,
  executeIdempotentUpload,
  isAcceptedDocumentMime,
  isHeicMime,
  pageLabel,
  segmentText,
  type PendingDocumentUpload,
} from "@recourse/core/documents";
import { pickDocumentFromDevice } from "@/lib/documentPicker";

function sampleDoc(id = "doc-1"): MatterDocument {
  return {
    id,
    matter_id: "m-1",
    state: "active",
    revision: 1,
    current_version_id: "v1",
    versions: [
      {
        id: "v1",
        state: "quarantined",
        state_reason: null,
        detected_type: "application/pdf",
        size_bytes: 12000,
        page_count: 2,
        uploaded_at: new Date().toISOString(),
        superseded: false,
        model_eligible: false,
        extraction: null,
      },
    ],
  };
}

describe("packages/core/documents", () => {
  test("reuses the same idempotency key across upload retries", async () => {
    const seenKeys: string[] = [];
    let attempt = 0;
    const fakeApi = {
      uploadDocument: jest.fn(async (_matterId, _file, opts) => {
        seenKeys.push(opts?.idempotencyKey ?? "");
        attempt += 1;
        if (attempt === 1) throw new Error("network dropped");
        return { document: sampleDoc(), deduplicated: false };
      }),
    };

    const pending: PendingDocumentUpload = {
      idempotencyKey: createUploadIdempotencyKey(() => "fixed-uuid-1"),
      matterId: "m-1",
      fileName: "lease.pdf",
      contentType: "application/pdf",
      file: new Blob(["pdf-bytes"], { type: "application/pdf" }),
      status: "queued",
      error: null,
    };

    await expect(executeIdempotentUpload(fakeApi, pending)).rejects.toThrow("network dropped");
    const res = await executeIdempotentUpload(fakeApi, pending);
    expect(res.document.id).toBe("doc-1");
    expect(seenKeys).toEqual(["doc_fixed-uuid-1", "doc_fixed-uuid-1"]);
  });

  test("rejects unsupported MIME types before calling the API", async () => {
    const fakeApi = { uploadDocument: jest.fn() };
    const pending: PendingDocumentUpload = {
      idempotencyKey: "doc_1",
      matterId: "m-1",
      fileName: "photo.heic",
      contentType: "image/heic",
      file: new Blob(["heic"]),
      status: "queued",
      error: null,
    };

    await expect(executeIdempotentUpload(fakeApi, pending)).rejects.toThrow(
      "Only PDF, DOCX, PNG and JPEG files are accepted.",
    );
    expect(fakeApi.uploadDocument).not.toHaveBeenCalled();
    expect(isAcceptedDocumentMime("application/pdf")).toBe(true);
    expect(isAcceptedDocumentMime("image/heic")).toBe(false);
    expect(isHeicMime("image/heic", "photo.heic")).toBe(true);
    expect(isHeicMime(null, "IMG_001.HEIC")).toBe(true);
  });

  test("segments text by in-text anchors and skips overlapping or invalid anchors", () => {
    const text = "Clause 1: Rent is 1000. Clause 2: Deposit is 1450.";
    const anchors: DocumentTextAnchor[] = [
      { anchor_id: "a2", start: 24, end: 50, page: 2, printed_page_label: "ii", in_text: true },
      { anchor_id: "a1", start: 0, end: 23, page: 1, printed_page_label: null, in_text: true },
      // Overlapping with a1 — must be skipped.
      { anchor_id: "overlap", start: 10, end: 20, page: 1, printed_page_label: null, in_text: true },
      // Not in_text — must be skipped.
      { anchor_id: "missing", start: 0, end: 5, page: 1, printed_page_label: null, in_text: false },
    ];

    const segs = segmentText(text, anchors);
    expect(segs).toEqual([
      { text: "Clause 1: Rent is 1000.", anchorId: "a1" },
      { text: " ", anchorId: null },
      { text: "Clause 2: Deposit is 1450.", anchorId: "a2" },
    ]);
    expect(pageLabel(anchors[0])).toBe("Page ii");
    expect(pageLabel(anchors[1])).toBe("Page 1");
    expect(documentSizeLabel(2_500_000)).toBe("2.5 MB");
    expect(documentSizeLabel(12_000)).toBe("12 KB");
    expect(documentTypeLabel("application/pdf")).toBe("PDF document");
    expect(DOCUMENT_STATES.quarantined.label).toBe("Waiting for a safety scan");
  });
});

describe("mobile/src/lib/documentPicker", () => {
  test("returns unavailable cleanly when native picker is not linked", async () => {
    const res = await pickDocumentFromDevice(null);
    expect(res.status).toBe("unavailable");
  });

  test("rejects HEIC images with plain guidance before upload", async () => {
    const res = await pickDocumentFromDevice({
      getDocumentAsync: async () => ({
        canceled: false,
        assets: [{ uri: "file:///tmp/photo.heic", name: "photo.heic", mimeType: "image/heic" }],
      }),
    });
    expect(res.status).toBe("unsupported");
    if (res.status === "unsupported") {
      expect(res.reason).toContain("HEIC");
    }
  });

  test("returns cancelled when the person dismisses the picker", async () => {
    const res = await pickDocumentFromDevice({
      getDocumentAsync: async () => ({ canceled: true }),
    });
    expect(res.status).toBe("cancelled");
  });
});
