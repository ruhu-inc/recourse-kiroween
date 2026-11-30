// Typing your own handle (D54): the format is checked on the device, then the
// server is asked about your own handle (account=true), and a taken handle
// offers its alternatives.
import { act, fireEvent, render, screen } from "@testing-library/react-native";
import { useState } from "react";
import { api } from "@recourse/core/api";
import { HandleInput, type HandleStatus } from "@/components/HandleInput";

// The icon package ships ES modules only; the icons don't matter here.
jest.mock("lucide-react-native", () => ({ Check: () => null, X: () => null }));
jest.useFakeTimers();

function Harness({ initial = "" }: { initial?: string }) {
  const [value, setValue] = useState(initial);
  const [, setStatus] = useState<HandleStatus>("idle");
  return <HandleInput value={value} onChange={setValue} current="quiet-river-482" onStatus={setStatus} />;
}

afterEach(() => jest.restoreAllMocks());

test("says why text cannot be a handle without asking the server", async () => {
  const check = jest.spyOn(api, "checkHandle");
  await render(<Harness />);
  await fireEvent.changeText(screen.getByLabelText("New handle"), "1Ada");
  expect(screen.getByText("Start with a letter.")).toBeTruthy();
  await act(async () => { jest.advanceTimersByTime(400); });
  expect(check).not.toHaveBeenCalled();
});

test("your current handle is yours without a check", async () => {
  const check = jest.spyOn(api, "checkHandle");
  await render(<Harness initial="quiet-river-482" />);
  expect(screen.getByText("This is your handle now.")).toBeTruthy();
  expect(check).not.toHaveBeenCalled();
});

test("asks about your own handle and offers alternatives when it is taken", async () => {
  const check = jest.spyOn(api, "checkHandle").mockResolvedValue({
    handle: "ada-lagos", available: false, reason: "taken",
    message: "@ada-lagos is taken.", similar_to: null, suggestions: ["ada-lagos-2"],
  });
  await render(<Harness />);
  await fireEvent.changeText(screen.getByLabelText("New handle"), "Ada-Lagos");
  await act(async () => { jest.advanceTimersByTime(400); });
  expect(check).toHaveBeenCalledWith("ada-lagos", null, expect.anything(), null, true);
  expect(await screen.findByText("@ada-lagos is taken.")).toBeTruthy();
  await fireEvent.press(screen.getByLabelText("Use @ada-lagos-2"));
  expect(screen.getByDisplayValue("ada-lagos-2")).toBeTruthy();
});
