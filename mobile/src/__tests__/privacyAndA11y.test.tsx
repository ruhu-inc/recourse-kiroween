// Component tests for PrivacyCover (app-switcher shield), FactCheckCard,
// DeleteAccountScreen, and sign-out memory clearing (Requirements 6.1, 12.1,
// 12.3, 13.2, 14.1, 14.2).
import { act, fireEvent, render, screen } from "@testing-library/react-native";
import { AppState, type AppStateStatus } from "react-native";
import { api, type FactView } from "@recourse/core/api";
import { FactCheckCard } from "@/components/FactCheckCard";
import { PrivacyCover } from "@/components/PrivacyCover";
import DeleteAccountScreen from "@/app/(app)/delete-account";
import { documentName, rememberDocumentName } from "@/lib/documentNames";
import { queryClient } from "@/lib/session";

jest.mock("expo-router", () => ({
  router: { replace: jest.fn(), back: jest.fn(), push: jest.fn() },
  Stack: { Screen: () => null },
}));

jest.mock("@/lib/firebaseAuth", () => ({
  useFirebaseAuth: () => ({ signOut: jest.fn(async () => undefined) }),
}));

afterEach(() => {
  jest.restoreAllMocks();
  queryClient.clear();
});

describe("PrivacyCover", () => {
  test("hides content when the app leaves the active foreground", async () => {
    let listener: ((state: AppStateStatus) => void) | null = null;
    jest.spyOn(AppState, "addEventListener").mockImplementation((_type, cb) => {
      listener = cb;
      return { remove: jest.fn() } as unknown as ReturnType<typeof AppState.addEventListener>;
    });

    await render(<PrivacyCover />);
    expect(screen.queryByTestId("privacy-cover")).toBeNull();

    await act(async () => {
      listener?.("background");
    });
    expect(screen.getByTestId("privacy-cover", { includeHiddenElements: true })).toBeTruthy();

    await act(async () => {
      listener?.("active");
    });
    expect(screen.queryByTestId("privacy-cover", { includeHiddenElements: true })).toBeNull();
  });
});

describe("FactCheckCard", () => {
  test("asks jurisdiction first, states nothing is used until confirmed, and confirms cleanly", async () => {
    const facts: FactView[] = [
      {
        id: "f-amount",
        key: "deposit_amount",
        value: "£1,450",
        origin: "extracted",
        confirmation_state: "candidate",
        version: 1,
        source_turn_id: null,
        source_quote: null,
        controlled_key: true,
      },
      {
        id: "f-jur",
        key: "jurisdiction",
        value: "England & Wales",
        origin: "extracted",
        confirmation_state: "candidate",
        version: 1,
        source_turn_id: null,
        source_quote: null,
        controlled_key: true,
      },
    ];
    const onConfirm = jest.fn(async () => undefined);
    const onReject = jest.fn(async () => undefined);

    await render(
      <FactCheckCard
        facts={facts}
        agentName="Ada"
        onConfirm={onConfirm}
        onReject={onReject}
        onReview={jest.fn()}
      />,
    );

    expect(screen.getByText(/England & Wales/)).toBeTruthy();
    expect(screen.getByText(/Nothing is used or shared until you confirm/)).toBeTruthy();

    await fireEvent.press(screen.getByRole("radio", { name: /Yes, that's right/i }));
    await fireEvent.press(screen.getByRole("button", { name: "Continue" }));
    expect(onConfirm).toHaveBeenCalledWith(facts[1]);
  });
});

describe("DeleteAccountScreen", () => {
  test("requires explicit DELETE confirmation, calls API, and clears in-memory cache", async () => {
    queryClient.setQueryData(["matters"], [{ id: "m-1" }]);
    rememberDocumentName("d1", "Tenancy.pdf");

    const delSpy = jest.spyOn(api, "requestAccountDeletion").mockResolvedValue({
      id: "del-req-1",
      state: "queued",
      requested_at: "2026-12-01T22:00:00Z",
      retention_summary: [
        {
          record_class: "Personal profile & memory",
          action: "deleted",
          reason: "Deleted immediately upon account deletion.",
        },
        {
          record_class: "Audit & billing records",
          action: "retained",
          reason: "Retained as required by law under retention classes.",
        },
      ],
    });

    await render(<DeleteAccountScreen />);

    const deleteBtn = screen.getByRole("button", { name: "Confirm and delete account" });
    expect(deleteBtn.props.accessibilityState?.disabled).toBe(true);

    await fireEvent.changeText(
      screen.getByLabelText("Type DELETE to confirm account deletion"),
      "DELETE",
    );
    await fireEvent.press(deleteBtn);

    expect(delSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        confirmation: "DELETE",
        client_request_id: expect.stringMatching(/^del_/),
      }),
    );
    expect(await screen.findByText("Account Deletion Requested")).toBeTruthy();
    expect(screen.getByText(/Audit & billing records · Retained/)).toBeTruthy();
    // In-memory cache and device document names are cleared immediately.
    expect(queryClient.getQueryData(["matters"])).toBeUndefined();
    expect(documentName("d1")).toBeNull();
  });
});
