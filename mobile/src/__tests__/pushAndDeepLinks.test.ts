// Tests for deep-link routing matching packages/core/src/routes.ts and the
// gated Expo push-token registration seam.
import { resolveDeepLink, resolvePushPayload } from "@/lib/deepLinks";
import {
  getActivePushDeviceId,
  registerPushDevice,
  resetActivePushDeviceId,
  unregisterPushDevice,
} from "@/lib/pushNotifications";

beforeEach(() => {
  resetActivePushDeviceId();
});

describe("mobile/src/lib/deepLinks", () => {
  test("resolves https universal links and recourse:// scheme URLs to shared routes", () => {
    expect(resolveDeepLink("https://getrecourse.tech/m/matter_42")).toEqual({
      route: { name: "matter", matterId: "matter_42" },
      href: "/m/matter_42",
      supportedInApp: true,
    });
    expect(resolveDeepLink("recourse://m/matter_42")).toEqual({
      route: { name: "matter", matterId: "matter_42" },
      href: "/m/matter_42",
      supportedInApp: true,
    });
    expect(resolveDeepLink("https://getrecourse.tech/lawyers")).toEqual({
      route: { name: "lawyers" },
      href: "/lawyers",
      supportedInApp: true,
    });
    expect(resolveDeepLink("recourse://notifications")).toEqual({
      route: { name: "notifications" },
      href: "/notifications",
      supportedInApp: true,
    });
  });

  test("routes web-only routes to Not in the App Yet and rejects unknown or unsafe paths", () => {
    expect(resolveDeepLink("https://getrecourse.tech/practice/inbox")).toEqual({
      route: { name: "practice", tab: "inbox" },
      href: "/+not-found",
      supportedInApp: false,
    });
    expect(resolveDeepLink("https://getrecourse.tech/unknown/path")).toBeNull();
    expect(resolveDeepLink("javascript:alert(1)")).toBeNull();
  });

  test("resolves content-free push payloads by opaque id only", () => {
    expect(resolvePushPayload({ kind: "matter", id: "m_99", secret: "ignored" })).toEqual({
      route: { name: "matter", matterId: "m_99" },
      href: "/m/m_99",
      supportedInApp: true,
    });
    expect(resolvePushPayload({ kind: "matter", id: "bad/id with spaces" })).toBeNull();
    expect(resolvePushPayload({ kind: "notifications" })).toEqual({
      route: { name: "notifications" },
      href: "/notifications",
      supportedInApp: true,
    });
  });
});

describe("mobile/src/lib/pushNotifications", () => {
  test("gates cleanly when no Expo push project id is configured", async () => {
    const client = { registerDevice: jest.fn(), unregisterDevice: jest.fn() };
    const result = await registerPushDevice({
      projectId: null,
      platform: "ios",
      client,
    });
    expect(result).toEqual({ status: "disabled", reason: "no_project_id" });
    expect(client.registerDevice).not.toHaveBeenCalled();
    expect(getActivePushDeviceId()).toBeNull();
  });

  test("registers device token when configured and unregisters cleanly on sign-out", async () => {
    const client = {
      registerDevice: jest.fn(async () => ({ id: "dev_123" })),
      unregisterDevice: jest.fn(async () => undefined),
    };
    const notificationsModule = {
      getPermissionsAsync: jest.fn(async () => ({ status: "granted" })),
      requestPermissionsAsync: jest.fn(async () => ({ status: "granted" })),
      getExpoPushTokenAsync: jest.fn(async () => ({ data: "ExponentPushToken[secret-token]" })),
    };

    const result = await registerPushDevice({
      projectId: "proj-1",
      platform: "ios",
      appVersion: "0.1.0",
      notificationsModule,
      client,
    });
    expect(result).toEqual({ status: "registered", deviceId: "dev_123" });
    expect(getActivePushDeviceId()).toBe("dev_123");
    expect(client.registerDevice).toHaveBeenCalledWith({
      platform: "ios",
      token: "ExponentPushToken[secret-token]",
      app_version: "0.1.0",
    });

    await unregisterPushDevice(client);
    expect(client.unregisterDevice).toHaveBeenCalledWith("dev_123");
    expect(getActivePushDeviceId()).toBeNull();
  });
});
