"""`desk chat`: interactive conversation (Ch 2). "Memory" = resending the history on every turn.
From Ch 4 every turn also retrieves policy chunks for the new message and answers from them (D-097)."""
import json
import re
from pathlib import Path

from desk import rag
from desk.llm import ModelCallFailed, ask_model
from desk.prompts import RAG

SESSIONS_DIR = Path(__file__).resolve().parent.parent / "sessions"   # git-ignored (D-081)
WINDOW_TOKENS = 3000                                                 # history limit (D-080)
HELP = 'Commands: /reset  /save <name>  /load <name>  /quit   Multi-line: start and end with """'


def estimate_tokens(text):
    return len(text) // 4 + 1          # rough: ~4 characters per token; used only for not-yet-measured text (D-079)


class Chat:
    def __init__(self, provider=None, model=None, temperature=None):
        self.provider, self.model, self.temperature = provider, model, temperature
        self.reset()

    def reset(self):
        self.history = []              # [{"role": "user" | "assistant", "content": "..."}, ...]
        self.last_input_tokens = 0     # exact size of the previous request, as reported by the provider
        self.last_context_tokens = 0   # part of that request that was retrieved chunks (not in history)
        self.last_chunks = []
        self.turns = self.total_in = self.total_out = 0

    def send(self, text, on_token=None):
        chunks = rag.search(text, history=self.history)   # follow-ups are rewritten into a full query (Ch 5)
        context = "\n\n".join(f"[{c['id']}]\n{c['text']}" for c in chunks)
        message = f"CONTEXT:\n{context}\n\nQUESTION: {text}"
        dropped = self._fit_window(message)
        result = ask_model(RAG, message, history=self.history, provider=self.provider, model=self.model,
                           temperature=self.temperature, on_token=on_token)
        # history keeps the plain question, not the chunks: old context would only fill the window
        self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": result["text"]}]
        self.last_context_tokens = estimate_tokens(context)   # sent last turn but not kept in history
        self.last_chunks = chunks
        self.provider, self.model = result["provider"], result["model"]   # record what was really used (not "default")
        self.last_input_tokens = result["input_tokens"]
        self.turns += 1
        self.total_in += result["input_tokens"]
        self.total_out += result["output_tokens"]
        return result, dropped

    def _fit_window(self, new_text):
        """Drop the oldest question+answer pairs until the next request should fit in WINDOW_TOKENS.
        The first pair stays pinned: turn 1 often says who the customer is and which order (D-085)."""
        if self.history:   # exact last request − its chunks (not kept) + last answer + new message
            size = (self.last_input_tokens - self.last_context_tokens
                    + estimate_tokens(self.history[-1]["content"]) + estimate_tokens(new_text))
        else:
            size = estimate_tokens(RAG) + estimate_tokens(new_text)
        dropped = 0
        while size > WINDOW_TOKENS and len(self.history) >= 4:     # keep pair 0, drop pair 1 (oldest unpinned)
            oldest_q, oldest_a = self.history[2:4]
            size -= estimate_tokens(oldest_q["content"]) + estimate_tokens(oldest_a["content"])
            del self.history[2:4]
            dropped += 1
        return dropped

    # --- sessions (JSON) -----------------------------------------------------------------------------
    def _path(self, name):
        if not re.fullmatch(r"[\w-]{1,40}", name or ""):    # letters, digits, _ and - only: no "../" paths
            raise ValueError("Session name: letters, digits, _ or - (max 40).")
        return SESSIONS_DIR / f"{name}.json"

    def save(self, name):
        SESSIONS_DIR.mkdir(exist_ok=True)
        state = {k: getattr(self, k) for k in ("provider", "model", "history", "last_input_tokens",
                                               "turns", "total_in", "total_out")}
        self._path(name).write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")

    def load(self, name):
        state = json.loads(self._path(name).read_text(encoding="utf-8"))
        for key, value in state.items():
            setattr(self, key, value)


def run(provider=None, model=None, temperature=None):
    chat = Chat(provider, model, temperature)
    print(f"Desk chat. {HELP}")
    while True:
        try:
            line = _read_message()
        except (EOFError, KeyboardInterrupt):           # Ctrl+Z / Ctrl+C ends the chat
            break
        if not line:
            continue
        if line.startswith("/"):
            if not _command(chat, line):
                break
            continue

        print("desk> ", end="", flush=True)
        try:
            result, dropped = chat.send(line, on_token=lambda piece: print(piece, end="", flush=True))
        except ModelCallFailed as err:
            print(f"\nError: {err}")
            continue
        note = f" · window dropped {dropped} old turn(s)" if dropped else ""
        print(f"\n--- turn {chat.turns} · in {result['input_tokens']} · out {result['output_tokens']}"
              f" · total in {chat.total_in} out {chat.total_out} · {result['latency_ms']} ms{note}")
        if chat.last_chunks and chat.last_chunks[0]["query"] != line:      # show what the search actually used
            print(f"--- searched for: {chat.last_chunks[0]['query']}")
        print("--- retrieved: " + "  ".join(f"{c['id']} {c['score']:.2f}" for c in chat.last_chunks))


def _read_message():
    """One line, or many lines between \"\"\" markers sent as one message (D-084)."""
    line = input("\nyou> ").strip()
    if not line.startswith('"""'):
        return line
    lines, line = [], line[3:]                      # text after the opening """ (often empty)
    while not line.endswith('"""'):                 # keep reading until a line ends with """
        lines.append(line)
        line = input("... ")
    lines.append(line[:-3])                         # text before the closing """
    return "\n".join(lines).strip()


def _command(chat, line):
    """Handle /reset, /save, /load, /quit. Returns False to end the chat."""
    cmd, _, arg = line.partition(" ")
    try:
        if cmd in ("/quit", "/exit"):
            return False
        if cmd == "/reset":
            chat.reset()
            print("History cleared.")
        elif cmd == "/save":
            chat.save(arg.strip())
            print(f"Saved to sessions/{arg.strip()}.json ({len(chat.history) // 2} turns).")
        elif cmd == "/load":
            chat.load(arg.strip())
            print(f"Loaded {arg.strip()}: {len(chat.history) // 2} turns, continue below.")
        else:
            print(HELP)
    except (ValueError, OSError) as err:               # bad name, missing file, ...
        print(f"Error: {err}")
    return True
