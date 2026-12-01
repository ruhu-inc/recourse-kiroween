// Expo push-token registration seam (Requirement 11.1, 11.2, 11.5).
//
// Cleanly gated when no Expo push project id is configured or when
// `expo-notifications` is not linked in the current build. Never logs the
// device push token, keeps the registered device id in memory only, and
// forgets it on sign-out or account deletion.
import { Platform } from "react-native";
import Constants from "expo-constants";
import { api } from "@recourse/core/api";

export interface PushRegistrationApi {
  registerDevice(body: { platform: "ios" | "android"; token: string; app_version: string }): Promise<{ id: string }>;
  unregisterDevice(deviceId: string): Promise<void>;
}

export interface ExpoNotificationsLike {
  getPermissionsAsync(): Promise<{ status: string }>;
  requestPermissionsAsync(): Promise<{ status: string }>;
  getExpoPushTokenAsync(options: { projectId: string }): Promise<{ data: string }>;
}

export type PushRegistrationResult =
  | { status: "registered"; deviceId: string }
  | { status: "disabled"; reason: "no_project_id" | "unsupported_platform" | "module_unavailable" | "permission_denied" | "empty_token" }
  | { status: "error" };

// Held in memory only so it can be unregistered on sign-out and never persisted.
let activeDeviceId: string | null = null;

export function getActivePushDeviceId(): string | null {
  return activeDeviceId;
}

export function resetActivePushDeviceId(): void {
  activeDeviceId = null;
}

export function configuredPushProjectId(): string | null {
  const fromEnv = process.env.EXPO_PUBLIC_EAS_PROJECT_ID?.trim();
  if (fromEnv) return fromEnv;
  const extra = Constants.expoConfig?.extra as { eas?: { projectId?: unknown } } | undefined;
  const fromExtra = typeof extra?.eas?.projectId === "string" ? extra.eas.projectId.trim() : "";
  return fromExtra || null;
}

function loadExpoNotifications(): ExpoNotificationsLike | null {
  try {
    // Dynamic require so builds without expo-notifications compile and test cleanly.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const mod = require("expo-notifications") as ExpoNotificationsLike | undefined;
    return mod && typeof mod.getExpoPushTokenAsync === "function" ? mod : null;
  } catch {
    return null;
  }
}

export async function registerPushDevice(options?: {
  projectId?: string | null;
  platform?: string;
  appVersion?: string;
  notificationsModule?: ExpoNotificationsLike | null;
  client?: PushRegistrationApi;
}): Promise<PushRegistrationResult> {
  const platform = options?.platform ?? Platform.OS;
  if (platform !== "ios" && platform !== "android") {
    return { status: "disabled", reason: "unsupported_platform" };
  }

  const projectId = options?.projectId !== undefined ? options.projectId : configuredPushProjectId();
  if (!projectId) {
    return { status: "disabled", reason: "no_project_id" };
  }

  const notifications =
    options?.notificationsModule !== undefined ? options.notificationsModule : loadExpoNotifications();
  if (!notifications) {
    return { status: "disabled", reason: "module_unavailable" };
  }

  try {
    let { status } = await notifications.getPermissionsAsync();
    if (status !== "granted") {
      const requested = await notifications.requestPermissionsAsync();
      status = requested.status;
    }
    if (status !== "granted") {
      return { status: "disabled", reason: "permission_denied" };
    }

    const tokenRes = await notifications.getExpoPushTokenAsync({ projectId });
    const token = tokenRes?.data?.trim();
    if (!token) {
      return { status: "disabled", reason: "empty_token" };
    }

    const client = options?.client ?? api;
    const appVersion = options?.appVersion ?? Constants.expoConfig?.version ?? "0.1.0";
    const reg = await client.registerDevice({
      platform,
      token,
      app_version: appVersion,
    });
    activeDeviceId = reg.id;
    return { status: "registered", deviceId: reg.id };
  } catch {
    // Never log the push token or raw error payload.
    return { status: "error" };
  }
}

export async function unregisterPushDevice(client: PushRegistrationApi = api): Promise<void> {
  const deviceId = activeDeviceId;
  activeDeviceId = null;
  if (!deviceId) return;
  try {
    await client.unregisterDevice(deviceId);
  } catch {
    // Best-effort cleanup on sign-out or deletion; token is already cleared locally.
  }
}
