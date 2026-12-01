// An answer's text, with the web app's rules (MessageContent.tsx): Markdown
// with GitHub tables, no HTML, no images, and only http(s) links without
// credentials. A link to one of the answer's sources is followed by a small
// numbered marker that opens that source in the list under the answer.
import { Fragment, type ReactNode } from "react";
import { Linking, StyleSheet, Text, View, type TextStyle } from "react-native";
import { Lexer, type Token, type Tokens } from "marked";
import { safeLink } from "@recourse/core/sources";
import { ANSWER_SIZE, font, radius, space, text, usePalette, type Palette } from "@/theme";

type Ctx = {
  c: Palette;
  base: TextStyle;
  citations?: readonly string[];
  onCite?: (index: number) => void;
};

export function Markdown({ text: source, citations, onCite, reading = true }: {
  text: string;
  citations?: readonly string[];
  onCite?: (index: number) => void;
  // Answers use the reading face; plain text (a lawyer's own words) the UI face.
  reading?: boolean;
}) {
  const c = usePalette();
  const base: TextStyle = reading
    ? { color: c.text, fontFamily: font.serif, fontSize: ANSWER_SIZE, lineHeight: ANSWER_SIZE * 1.55 }
    : { color: c.text, fontFamily: font.sans, fontSize: text.base, lineHeight: text.base * 1.5 };
  const tokens = Lexer.lex(source, { gfm: true });
  const ctx: Ctx = { c, base, citations, onCite };
  return <View style={{ gap: space[3] }}>{blocks(tokens, ctx)}</View>;
}

function blocks(tokens: Token[], ctx: Ctx): ReactNode[] {
  return tokens.map((t, i) => <Fragment key={i}>{block(t, ctx)}</Fragment>);
}

function block(t: Token, ctx: Ctx): ReactNode {
  const { c, base } = ctx;
  switch (t.type) {
    case "space":
    case "html":
    case "def":
      return null;
    case "heading": {
      const h = t as Tokens.Heading;
      const size = h.depth <= 2 ? text.xl : text.lg;
      return (
        <Text accessibilityRole="header"
          style={[base, { fontFamily: font.serifSemibold, fontSize: size, lineHeight: size * 1.3 }]}>
          {inline(h.tokens, ctx)}
        </Text>
      );
    }
    case "paragraph":
      return <Text style={base}>{inline((t as Tokens.Paragraph).tokens, ctx)}</Text>;
    case "text": {
      const tt = t as Tokens.Text;
      return <Text style={base}>{tt.tokens ? inline(tt.tokens, ctx) : tt.text}</Text>;
    }
    case "blockquote":
      return (
        <View style={{ borderLeftWidth: 2, borderLeftColor: c.borderStrong, paddingLeft: space[3], gap: space[2] }}>
          {blocks((t as Tokens.Blockquote).tokens, ctx)}
        </View>
      );
    case "list": {
      const l = t as Tokens.List;
      const start = typeof l.start === "number" ? l.start : 1;
      return (
        <View style={{ gap: space[1.5] }}>
          {l.items.map((item, i) => (
            <View key={i} style={{ flexDirection: "row", gap: space[2] }}>
              <Text style={[base, { minWidth: 18 }]}>{l.ordered ? `${start + i}.` : "•"}</Text>
              <View style={{ flex: 1, gap: space[1.5] }}>{blocks(item.tokens, ctx)}</View>
            </View>
          ))}
        </View>
      );
    }
    case "code":
      return (
        <View style={{ backgroundColor: c.surfaceSunken, borderRadius: radius.md, padding: space[3] }}>
          <Text style={{ color: c.text, fontFamily: font.mono, fontSize: text.sm }}>{(t as Tokens.Code).text}</Text>
        </View>
      );
    case "hr":
      return <View style={{ height: StyleSheet.hairlineWidth, backgroundColor: c.divider }} />;
    case "table": {
      const tb = t as Tokens.Table;
      // A narrow screen has no room for columns: each row becomes a small
      // card of "Header: value" lines, which a screen reader reads in order.
      return (
        <View style={{ gap: space[2] }}>
          {tb.rows.map((row, r) => (
            <View key={r} style={{ borderWidth: 1, borderColor: c.border, borderRadius: radius.md, padding: space[3], gap: space[1] }}>
              {row.map((cell, i) => (
                <Text key={i} style={[base, { fontSize: text.base, lineHeight: text.base * 1.45 }]}>
                  {tb.header[i] ? <Text style={{ fontFamily: font.serifSemibold }}>{inline(tb.header[i].tokens, ctx)}: </Text> : null}
                  {inline(cell.tokens, ctx)}
                </Text>
              ))}
            </View>
          ))}
        </View>
      );
    }
    default: {
      const raw = (t as { text?: unknown }).text;
      return typeof raw === "string" ? <Text style={base}>{raw}</Text> : null;
    }
  }
}

function inline(tokens: Token[] | undefined, ctx: Ctx): ReactNode[] {
  if (!tokens) return [];
  return tokens.map((t, i) => <Fragment key={i}>{span(t, ctx)}</Fragment>);
}

function span(t: Token, ctx: Ctx): ReactNode {
  const { c } = ctx;
  switch (t.type) {
    case "html":
    case "image":
      return null;
    case "text": {
      const tt = t as Tokens.Text;
      return tt.tokens ? inline(tt.tokens, ctx) : decode(tt.text);
    }
    case "escape":
      return (t as Tokens.Escape).text;
    case "strong":
      return <Text style={{ fontWeight: "600" }}>{inline((t as Tokens.Strong).tokens, ctx)}</Text>;
    case "em":
      return <Text style={{ fontStyle: "italic" }}>{inline((t as Tokens.Em).tokens, ctx)}</Text>;
    case "del":
      return <Text style={{ textDecorationLine: "line-through" }}>{inline((t as Tokens.Del).tokens, ctx)}</Text>;
    case "codespan":
      return <Text style={{ fontFamily: font.mono, fontSize: text.md, backgroundColor: c.surfaceSunken }}>{decode((t as Tokens.Codespan).text)}</Text>;
    case "br":
      return "\n";
    case "link": {
      const l = t as Tokens.Link;
      const children = inline(l.tokens, ctx);
      const href = safeLink(l.href);
      // In-page references have no page to scroll to here; unsafe links are text.
      if (!href || href.startsWith("#")) return children;
      const index = ctx.citations ? ctx.citations.indexOf(href) : -1;
      const onCite = ctx.onCite;
      return (
        <>
          <Text accessibilityRole="link" onPress={() => void Linking.openURL(href)}
            style={{ textDecorationLine: "underline", textDecorationColor: c.linkUnderline }}>
            {children}
          </Text>
          {index >= 0 && onCite ? (
            <Text accessibilityRole="button" accessibilityLabel={`Source ${index + 1}`}
              onPress={() => onCite(index)}
              style={{ fontFamily: font.sansMedium, fontSize: text.xs, color: c.sourceChipText, backgroundColor: c.sourceChipBg }}>
              {` ${index + 1} `}
            </Text>
          ) : null}
        </>
      );
    }
    default: {
      const raw = (t as { text?: unknown }).text;
      return typeof raw === "string" ? decode(raw) : null;
    }
  }
}

// marked escapes these in text tokens for HTML output; a Text shows them raw.
function decode(s: string): string {
  return s.replace(/&(amp|lt|gt|quot|#39);/g, (_, e: string) =>
    ({ amp: "&", lt: "<", gt: ">", quot: '"', "#39": "'" })[e] ?? _);
}
