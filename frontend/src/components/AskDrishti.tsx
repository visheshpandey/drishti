import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { AskResponse } from "../types";
import "./askdrishti.css";

const SUGGESTED = [
  "Which district is the biggest source of smoke reaching Delhi today?",
  "Which 5 districts have the highest estimated PM2.5 today?",
  "What is the 48-hour smoke forecast for Chandigarh?",
  "आज दिल्ली की हवा में धुआँ कहाँ से आया?",
  "सबसे ज़्यादा प्रदूषित ज़िले कौन से हैं?",
  "दिल्ली में 10% पेड़ बढ़ाने से कितनी ठंडक होगी?",
];

interface Msg { role: "user" | "assistant"; content: string; res?: AskResponse; error?: boolean }

export default function AskDrishti({ go }: { go: (t: never) => void }) {
  const [enabled, setEnabled] = useState(false);
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => { api.askStatus().then((s) => setEnabled(s.enabled)).catch(() => setEnabled(false)); }, []);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs, busy]);

  if (!enabled) return null;

  const send = async (text: string) => {
    const question = text.trim();
    if (!question || busy) return;
    const history = msgs.filter((m) => !m.error).map((m) => ({ role: m.role, content: m.content }));
    setMsgs((m) => [...m, { role: "user", content: question }]);
    setQ("");
    setBusy(true);
    try {
      const res = await api.ask({ question, history });
      setMsgs((m) => [...m, { role: "assistant", content: res.answer, res }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", content: (e as Error).message, error: true }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {!open && <button className="ask-fab" onClick={() => setOpen(true)} aria-label="Open Ask Drishti">Ask Drishti</button>}
      {open && (
        <aside className="ask-drawer" role="dialog" aria-label="Ask Drishti">
          <header>
            <strong>Ask Drishti <small>पूछिए</small></strong>
            <button onClick={() => setOpen(false)} aria-label="Close">×</button>
          </header>
          <div className="ask-body">
            {msgs.length === 0 && (
              <div className="ask-suggest">
                <p>Ask in English, Hindi or Hinglish. Answers come only from Drishti's data tools.</p>
                {SUGGESTED.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={`ask-msg ${m.role}${m.error ? " err" : ""}`}>
                <div className="ask-text">{m.content}</div>
                {m.res?.provenance && <span className={`badge badge-${m.res.provenance}`}>{m.res.provenance === "live" ? "LIVE DATA" : m.res.provenance === "mixed" ? "PARTLY DEMO" : "DEMO DATA"}</span>}
                {m.res?.cards.map((c, j) => (
                  <div key={j} className="ask-card">
                    <b>{c.title}</b>
                    <ul>{c.rows.map((r, k) => <li key={k}><span>{r.label}</span><span>{r.value}</span></li>)}</ul>
                    {c.show_on_map && <button onClick={() => { go(c.show_on_map!.tab as never); setOpen(false); }}>Show on map</button>}
                  </div>
                ))}
                {m.res && m.res.tool_calls.length > 0 && (
                  <div className="ask-tools">Tools used: {m.res.tool_calls.map((t) => `${t.name}${t.error ? " (error)" : ""} ${t.ms} ms`).join(", ")}</div>
                )}
              </div>
            ))}
            {busy && <div className="ask-msg assistant"><div className="ask-text">Thinking…</div></div>}
            <div ref={end} />
          </div>
          <form onSubmit={(e) => { e.preventDefault(); send(q); }}>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask a question / प्रश्न पूछें" maxLength={1000} />
            <button type="submit" disabled={busy || !q.trim()}>Send</button>
          </form>
        </aside>
      )}
    </>
  );
}
