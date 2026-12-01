"""The `desk` command line. Reads what you typed and calls the right function.

    desk ask "your question"     send one question to the model
    desk chat                    interactive chat with memory
    desk usage                   show model-call totals (from logs/usage.csv)
"""
import argparse
import sys

from desk import chat, usage
from desk.llm import ModelCallFailed, ask_model
from desk.prompts import DESK


def build_parser():
    parser = argparse.ArgumentParser(prog="desk", description="Desk: Meridian Supply Co.'s assistant")
    sub = parser.add_subparsers(dest="command", required=True)   # every run needs a sub-command

    # Options shared by `ask` and `chat` (a "parent" parser, defined once)
    model_opts = argparse.ArgumentParser(add_help=False)
    model_opts.add_argument("--provider", choices=["groq", "azure", "bedrock"],
                            help="which provider (default: LLM_PROVIDER in .env)")
    model_opts.add_argument("--model", help="override the provider's model/deployment")
    model_opts.add_argument("--temperature", type=float, default=None,     # "0.5" arrives as 0.5
                            help="randomness: 0 = most repeatable, 1 = more varied")

    ask = sub.add_parser("ask", parents=[model_opts], help="ask Desk one question")
    ask.add_argument("question", help="the question, in quotes")
    ask.add_argument("--fake-429", action="store_true",              # a switch: present = True
                     help="pretend the provider rate-limited us (to test retries)")

    sub.add_parser("chat", parents=[model_opts], help="interactive chat with memory (/reset /save /load /quit)")
    sub.add_parser("usage", help="show totals of all model calls so far")
    return parser


def main():
    args = build_parser().parse_args()      # reads sys.argv;
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows may default to cp1252 (no ₹, ‑, …)

    if args.command == "ask":
        try:
            result = ask_model(DESK, args.question, model=args.model,
                               temperature=args.temperature, fake_429=args.fake_429,
                               provider=args.provider,
                               on_token=lambda piece: print(piece, end="", flush=True))  # stream to screen
        except ModelCallFailed as err:
            print(f"Error: {err}", file=sys.stderr)   # clear message, no traceback
            sys.exit(1)                                # non-zero exit code = "failed"
        print()                                        # end the streamed line
        # Usage footer, on every call (Ch 1 Done when)
        print(f"\n--- {result['model']} · in {result['input_tokens']} tokens · out {result['output_tokens']} tokens"
              f" · {result['latency_ms']} ms · est ${result['est_cost']:.4f}")
    elif args.command == "chat":
        chat.run(provider=args.provider, model=args.model, temperature=args.temperature)
    elif args.command == "usage":
        totals = usage.summary_by_provider()
        if not totals:
            print("No model calls logged yet (logs/usage.csv is empty).")
            return
        print(f"{'provider':<10}{'calls':>7}{'tokens in':>12}{'tokens out':>12}{'est cost (USD)':>16}")
        for provider, t in totals.items():
            print(f"{provider:<10}{t['calls']:>7}{t['input_tokens']:>12}{t['output_tokens']:>12}{t['est_cost']:>16.4f}")
        spent = sum(t["est_cost"] for t in totals.values())
        print(f"\nTotal: ${spent:.4f} estimated at list prices, cap MAX_SPEND_USD = ${usage.max_spend():.2f}")


if __name__ == "__main__":
    main()
