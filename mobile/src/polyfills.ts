// Web APIs the shared core uses that Hermes lacks or only partly implements:
// URL parsing (hostname, protocol) and crypto.randomUUID for idempotency keys.
import "react-native-url-polyfill/auto";
import { randomUUID } from "expo-crypto";

const g = globalThis as { crypto?: { randomUUID?: () => string } };
if (!g.crypto) g.crypto = {};
if (typeof g.crypto.randomUUID !== "function") g.crypto.randomUUID = randomUUID;
