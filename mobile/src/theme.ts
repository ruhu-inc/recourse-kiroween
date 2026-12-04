// The design system on the device: the same tokens as the web app
// (packages/tokens, generated from tokens.css), light and dark. Greys and
// black; colour only for state.
import { useColorScheme } from "react-native";
import { colors, control, radius, space, text } from "@recourse/tokens";

export type Palette = { readonly [K in keyof typeof colors.light]: string };

export function usePalette(): Palette {
  return useColorScheme() === "dark" ? colors.dark : colors.light;
}

// React Native picks a font file per weight, so each weight is its own family.
// Loaded in the root layout from @expo-google-fonts.
export const font = {
  sans: "Inter_400Regular",
  sansMedium: "Inter_500Medium",
  sansSemibold: "Inter_600SemiBold",
  serif: "SourceSerif4_400Regular",
  serifSemibold: "SourceSerif4_600SemiBold",
  serifItalic: "SourceSerif4_400Regular_Italic",
  mono: "JetBrainsMono_400Regular",
} as const;

// Answers use the same font and size as your own messages (15, Inter), as on
// the web and in ChatGPT and Grok.
export const ANSWER_SIZE = text.base;

// The smallest comfortable touch target (Apple HIG and Material: 44pt/48dp).
export const TOUCH = control.lg;

export { control, radius, space, text };
