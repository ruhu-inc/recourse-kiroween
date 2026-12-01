// The public legal pages, opened in the browser from sign-in and Account.
import { Linking } from "react-native";
import { API_BASE_URL } from "@/config";

export type LegalPage = "terms-of-service" | "privacy-policy";

// Served by the same host as the API in production (Firebase Hosting).
export function openLegalPage(page: LegalPage) {
  void Linking.openURL(`${API_BASE_URL}/${page}/`);
}
