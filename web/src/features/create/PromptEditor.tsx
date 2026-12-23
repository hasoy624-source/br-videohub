import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import { Compartment, EditorState, type Extension } from "@codemirror/state";
import { Decoration, EditorView, MatchDecorator, ViewPlugin, keymap, placeholder as cmPlaceholder, type DecorationSet, type ViewUpdate } from "@codemirror/view";
import { defaultKeymap, history, historyKeymap, insertNewline } from "@codemirror/commands";

export type PromptEditorHandle = { insert: (text: string) => void; focus: () => void; replaceAll: (text: string) => void };

function marker(re: RegExp, cls: string) {
  const deco = new MatchDecorator({ regexp: re, decoration: () => Decoration.mark({ class: cls }) });
  return ViewPlugin.fromClass(
    class {
      decorations: DecorationSet;
      constructor(view: EditorView) {
        this.decorations = deco.createDeco(view);
      }
      update(u: ViewUpdate) {
        this.decorations = deco.updateDeco(u, this.decorations);
      }
    },
    { decorations: (v) => v.decorations },
  );
}

const theme = EditorView.theme(
  {
    "&": { color: "var(--color-ink)", backgroundColor: "transparent", fontSize: "14px" },
    "&.cm-focused": { outline: "none" },
    ".cm-scroller": { fontFamily: "var(--font-sans)", lineHeight: "1.7", overflow: "auto" },
    ".cm-content": { padding: "6px 0", caretColor: "#ccff00" },
    ".cm-line": { padding: "0 2px" },
    ".cm-cursor, .cm-dropCursor": { borderLeftColor: "#ccff00", borderLeftWidth: "2px" },
    "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection": { backgroundColor: "rgba(204,255,0,0.22) !important" },
    ".cm-placeholder": { color: "var(--color-ink-4)" },
    ".cm-h3-section": { color: "#ccff00", fontWeight: "600", letterSpacing: "0.01em" },
    ".cm-h3-pic": { background: "rgba(204,255,0,0.12)", color: "#e6ff8a", borderRadius: "5px", padding: "1px 3px", border: "1px solid rgba(204,255,0,0.25)" },
    ".cm-h3-aud": { background: "rgba(90,184,255,0.14)", color: "#9fd4ff", borderRadius: "5px", padding: "1px 3px", border: "1px solid rgba(90,184,255,0.25)" },
    ".cm-h3-subj": { color: "#c4b5fd", fontWeight: "500" },
    ".cm-h3-shot": { color: "#fbbf77", fontWeight: "600" },
    ".cm-h3-time": { color: "#fbbf77", fontVariantNumeric: "tabular-nums" },
    ".cm-h3-d": { color: "#7ee8b8", background: "rgba(61,220,151,0.08)", borderRadius: "4px" },
    ".cm-h3-spk": { color: "#7ee8b8", fontWeight: "600" },
  },
  { dark: true },
);

const highlighting: Extension[] = [
  marker(/^(subject_definitions|summary|retention_analysis|detailed_description|overall_soundscape|non_diegetic_music):/gm, "cm-h3-section"),
  marker(/<Picture \d+>/g, "cm-h3-pic"),
  marker(/<(?:Audio|Video) \d+>/g, "cm-h3-aud"),
  marker(/<Subject \d+>/g, "cm-h3-subj"),
  marker(/\[Shot \d+\]/g, "cm-h3-shot"),
  marker(/\bAt \d\d:\d\d\.\d{3}\b/g, "cm-h3-time"),
  marker(/<d>[\s\S]*?<\/d>/g, "cm-h3-d"),
  marker(/\(S\d+(?:,S\d+)*\)/g, "cm-h3-spk"),
];

export const PromptEditor = forwardRef<PromptEditorHandle, { value: string; onChange: (v: string) => void; onSubmit?: () => void; placeholder?: string; minHeight?: number; maxHeight?: number }>(
  function PromptEditor({ value, onChange, onSubmit, placeholder, minHeight = 96, maxHeight = 360 }, ref) {
    const host = useRef<HTMLDivElement>(null);
    const view = useRef<EditorView | null>(null);
    const onChangeRef = useRef(onChange);
    const onSubmitRef = useRef(onSubmit);
    const ph = useRef(new Compartment());
    onChangeRef.current = onChange;
    onSubmitRef.current = onSubmit;

    useEffect(() => {
      if (!host.current) return;
      const state = EditorState.create({
        doc: value,
        extensions: [
          history(),
          keymap.of([
            { key: "Mod-Enter", run: () => (onSubmitRef.current?.(), true) },
            { key: "Shift-Enter", run: insertNewline },
            ...defaultKeymap,
            ...historyKeymap,
          ]),
          EditorView.lineWrapping,
          ph.current.of(cmPlaceholder(placeholder ?? "")),
          theme,
          ...highlighting,
          EditorView.updateListener.of((u) => {
            if (u.docChanged) onChangeRef.current(u.state.doc.toString());
          }),
          EditorView.contentAttributes.of({ "aria-label": "提示词", spellcheck: "false" }),
        ],
      });
      view.current = new EditorView({ state, parent: host.current });
      return () => {
        view.current?.destroy();
        view.current = null;
      };
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // the placeholder depends on the mode
    useEffect(() => {
      view.current?.dispatch({ effects: ph.current.reconfigure(cmPlaceholder(placeholder ?? "")) });
    }, [placeholder]);

    // external value changes (load a spec, insert skeleton)
    useEffect(() => {
      const v = view.current;
      if (v && v.state.doc.toString() !== value) {
        v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: value } });
      }
    }, [value]);

    useImperativeHandle(ref, () => ({
      insert: (text: string) => {
        const v = view.current;
        if (!v) return;
        const { from, to } = v.state.selection.main;
        v.dispatch({ changes: { from, to, insert: text }, selection: { anchor: from + text.length } });
        v.focus();
      },
      focus: () => view.current?.focus(),
      replaceAll: (text: string) => {
        const v = view.current;
        if (!v) return;
        v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: text } });
      },
    }));

    return <div ref={host} className="h3-editor w-full" style={{ ["--cm-min" as string]: `${minHeight}px`, ["--cm-max" as string]: `${maxHeight}px` }} />;
  },
);
