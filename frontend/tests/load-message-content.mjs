import { createRequire } from "node:module";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
export const { MessageContent } = loadSource("../src/components/MessageContent.tsx", (id) =>
  id === "react-markdown" ? { default: Markdown }
    : id === "remark-gfm" ? { default: remarkGfm } : require(id));
