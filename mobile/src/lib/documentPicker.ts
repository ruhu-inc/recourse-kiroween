// Device file picker seam for uploading private documents.
//
// Uses expo-document-picker when linked in a native development build, and
// fails cleanly without crashing when running in a build without that native
// module. Validates accepted MIME types (PDF, DOCX, PNG, JPEG) and rejects
// unconverted HEIC images before upload.
import { ACCEPTED_DOCUMENT_MIME_LIST, isAcceptedDocumentMime, isHeicMime } from "@recourse/core/documents";

export interface PickedDocument {
  name: string;
  mimeType: string;
  uri: string;
  blob: Blob;
  cleanup?: () => Promise<void>;
}

export type PickResult =
  | { status: "picked"; file: PickedDocument }
  | { status: "cancelled" }
  | { status: "unavailable"; reason: string }
  | { status: "unsupported"; reason: string };

interface ExpoDocumentPickerAsset {
  uri: string;
  name: string;
  mimeType?: string;
}

interface ExpoDocumentPickerLike {
  getDocumentAsync(options: {
    type: readonly string[];
    copyToCacheDirectory?: boolean;
    multiple?: boolean;
  }): Promise<{ canceled: boolean; assets?: ExpoDocumentPickerAsset[] }>;
}

function loadDocumentPicker(): ExpoDocumentPickerLike | null {
  try {
    // Dynamic require so builds without expo-document-picker still compile and test cleanly.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const mod = require("expo-document-picker") as ExpoDocumentPickerLike | undefined;
    return mod && typeof mod.getDocumentAsync === "function" ? mod : null;
  } catch {
    return null;
  }
}

export async function pickDocumentFromDevice(
  pickerOverride?: ExpoDocumentPickerLike | null,
): Promise<PickResult> {
  const picker = pickerOverride !== undefined ? pickerOverride : loadDocumentPicker();
  if (!picker) {
    return {
      status: "unavailable",
      reason: "Document picking requires a development build with the native files picker enabled.",
    };
  }
  const res = await picker.getDocumentAsync({
    type: [...ACCEPTED_DOCUMENT_MIME_LIST],
    copyToCacheDirectory: true,
    multiple: false,
  });
  if (res.canceled || !res.assets?.length) {
    return { status: "cancelled" };
  }
  const asset = res.assets[0];
  const mime = asset.mimeType || inferMimeFromName(asset.name);
  if (isHeicMime(mime, asset.name)) {
    return {
      status: "unsupported",
      reason: "HEIC photos must be converted to JPEG before upload. Only PDF, DOCX, PNG and JPEG files are accepted.",
    };
  }
  if (!isAcceptedDocumentMime(mime)) {
    return {
      status: "unsupported",
      reason: "Only PDF, DOCX, PNG and JPEG files are accepted.",
    };
  }
  const fetched = await fetch(asset.uri);
  const blob = await fetched.blob();
  return {
    status: "picked",
    file: {
      name: asset.name,
      mimeType: mime,
      uri: asset.uri,
      blob,
    },
  };
}

function inferMimeFromName(name: string): string {
  const lower = name.toLowerCase();
  if (lower.endsWith(".pdf")) return "application/pdf";
  if (lower.endsWith(".docx")) {
    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
  }
  if (lower.endsWith(".png")) return "image/png";
  if (lower.endsWith(".jpg") || lower.endsWith(".jpeg")) return "image/jpeg";
  if (lower.endsWith(".heic") || lower.endsWith(".heif")) return "image/heic";
  return "application/octet-stream";
}
