// The answer renderer keeps the web app's rules: no HTML, no images, only
// http(s) links without credentials, and numbered markers for cited sources.
import { fireEvent, render, screen } from "@testing-library/react-native";
import { Linking } from "react-native";
import { Markdown } from "@/components/Markdown";

jest.spyOn(Linking, "openURL").mockResolvedValue(undefined);

test("renders text, emphasis and lists", async () => {
  await render(<Markdown text={"**Notice** periods:\n\n1. One week\n2. Two weeks"} />);
  expect(screen.getByText("Notice")).toBeTruthy();
  expect(screen.getByText("One week")).toBeTruthy();
  expect(screen.getByText("2.")).toBeTruthy();
});

test("drops raw HTML tags and images", async () => {
  // As on the web (react-markdown skipHtml): tags go, the words between them
  // stay as plain text, never markup.
  await render(<Markdown text={'Before <script>alert(1)</script> after\n\n![tracker](https://evil.example/x.png)'} />);
  expect(screen.getByText("Before alert(1) after")).toBeTruthy();
  expect(screen.queryByText(/script/)).toBeNull();
  expect(screen.queryByText(/tracker/)).toBeNull();
});

test("opens only safe links; others stay plain text", async () => {
  await render(<Markdown text={"[Act](https://example.gov/act) and [bad](javascript:alert(1)) and [creds](https://u:p@example.com)"} />);
  fireEvent.press(screen.getByRole("link", { name: "Act" }));
  expect(Linking.openURL).toHaveBeenCalledWith("https://example.gov/act");
  expect(screen.queryByRole("link", { name: "bad" })).toBeNull();
  expect(screen.queryByRole("link", { name: "creds" })).toBeNull();
  expect(screen.getByText(/and bad and creds/)).toBeTruthy();
});

test("a cited link gets a numbered source marker", async () => {
  const onCite = jest.fn();
  await render(<Markdown text={"See [the Act](https://example.gov/act)."}
    citations={["https://example.gov/act"]} onCite={onCite} />);
  fireEvent.press(screen.getByRole("button", { name: "Source 1" }));
  expect(onCite).toHaveBeenCalledWith(0);
});
