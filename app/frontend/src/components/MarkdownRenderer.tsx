import React, { useEffect, useId, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import rehypeHighlight from "rehype-highlight";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import mermaid from "mermaid";

mermaid.initialize({ startOnLoad: false, theme: "dark", securityLevel: "strict" });

const SANITIZE_SCHEMA = {
  ...defaultSchema,
  attributes: {
    ...defaultSchema.attributes,
    code: [...(defaultSchema.attributes?.code || []), ["className"]],
    span: [...(defaultSchema.attributes?.span || []), ["className"], ["style"]],
    div: [...(defaultSchema.attributes?.div || []), ["className"], ["style"]],
  },
};

function MermaidBlock({ chart }: { chart: string }) {
  const id = useId().replace(/:/g, "");
  const [svg, setSvg] = useState<string>("");
  const [err, setErr] = useState<string>("");

  useEffect(() => {
    let active = true;
    mermaid
      .render(`mmd_${id}`, chart)
      .then((res) => {
        if (active) setSvg(res.svg);
      })
      .catch((e) => {
        if (active) setErr(String(e));
      });
    return () => {
      active = false;
    };
  }, [chart, id]);

  if (err) {
    return <pre className="text-xs text-amber-300">{chart}</pre>;
  }
  if (!svg) {
    return <div className="text-xs text-slate-400 p-2">Rendering diagram...</div>;
  }
  return (
    <div
      className="my-2 overflow-x-auto rounded-lg bg-slate-900 p-3 border border-slate-700"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}

export const MarkdownRenderer: React.FC<{ content: string }> = ({ content }) => {
  return (
    <div className="prose-chat text-sm leading-relaxed break-words">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[
          [rehypeSanitize, SANITIZE_SCHEMA],
          rehypeKatex,
          rehypeHighlight,
        ]}
        components={{
          code({ className, children, ...props }) {
            const txt = String(children).replace(/\n$/, "");
            const match = /language-(\w+)/.exec(className || "");
            if (match && match[1] === "mermaid") {
              return <MermaidBlock chart={txt} />;
            }
            const isBlock = Boolean(match) || txt.includes("\n");
            if (!isBlock) {
              return (
                <code
                  className="rounded bg-slate-800/80 px-1.5 py-0.5 text-xs text-indigo-300 font-mono"
                  {...props}
                >
                  {children}
                </code>
              );
            }
            return (
              <code className={className} {...props}>
                {children}
              </code>
            );
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
};
