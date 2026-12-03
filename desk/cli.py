"""The `desk` command line. Reads what you typed and calls the right function.

    desk ingest                  load the policies into the vector store (safe to re-run)
    desk ask "your question"     answer using tools: orders, stock, catalog, policies, quotes (--debug: tool calls)
    desk chat                    interactive chat with memory
    desk extract <email file>    email → structured OrderRequest JSON  (--all: all 30 → results.jsonl)
    desk accuracy                score results.jsonl against the 15 hand labels
    desk usage                   show model-call totals (from logs/usage.csv)
"""
import argparse
import json
import sys

from desk import chat, extract, rag, tools, usage
from desk.llm import ModelCallFailed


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
    ask.add_argument("--debug", action="store_true", help="also print the retrieved chunks and their scores")
    sub.add_parser("ingest", help="load data/policies into the vector store (safe to re-run)")
    ev = sub.add_parser("eval-rag", help="score retrieval on data/golden.jsonl (recall@5, MRR) → ablation table")
    ev.add_argument("step", help='name of this row in the ablation table, e.g. "1 naive"')
    sub.add_parser("eval-faith", help="answer the golden questions and LLM-judge faithfulness (~80 Groq calls)")

    sub.add_parser("chat", parents=[model_opts], help="interactive chat with memory (/reset /save /load /quit)")
    ext = sub.add_parser("extract", parents=[model_opts], help="email → OrderRequest JSON (one file, or --all)")
    ext.add_argument("email_file", nargs="?", help="e.g. data/emails/email_08.txt")   # "?" = optional
    ext.add_argument("--all", action="store_true", help="all 30 emails → evidence/ch03/results.jsonl")
    ext.add_argument("--labelled", action="store_true",
                     help="only the 15 labelled emails → results_<model>.jsonl (model comparison)")
    acc = sub.add_parser("accuracy", help="score evidence/ch03/results.jsonl against data/labels.jsonl")
    acc.add_argument("--compare", action="store_true", help="one row per results_<model>.jsonl")
    sub.add_parser("usage", help="show totals of all model calls so far")
    return parser


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # first: --help prints inside parse_args (₹, ‑, →)
    args = build_parser().parse_args()      # reads sys.argv

    if args.command == "ask":
        try:
            result, trace = tools.ask_with_tools(args.question, model=args.model,   # tools from Ch 6 (D-109)
                                                 temperature=args.temperature, fake_429=args.fake_429,
                                                 provider=args.provider,
                                                 on_token=lambda piece: print(piece, end="", flush=True))
            if not trace:                              # answered without tools: the text was not streamed
                print(result["text"], end="")
        except ModelCallFailed as err:
            print(f"Error: {err}", file=sys.stderr)   # clear message, no traceback
            sys.exit(1)                                # non-zero exit code = "failed"
        print()                                        # end the streamed line
        # Usage footer, on every call (Ch 1 Done when)
        print(f"\n--- {result['model']} · in {result['input_tokens']} tokens · out {result['output_tokens']} tokens"
              f" · {result['latency_ms']} ms · est ${result['est_cost']:.4f}")
        if args.debug:                                 # which tools the model asked for, and what they returned
            print("\n--- tool calls (also in logs/tools.jsonl)")
            for name, arguments, res in trace:
                print(f"{name}({arguments}) → {json.dumps(res, ensure_ascii=False, default=str)[:160]}…")
    elif args.command == "ingest":
        rag.ingest()
    elif args.command == "eval-faith":
        rag.evaluate_faithfulness()
    elif args.command == "eval-rag":
        rag.evaluate(args.step)
    elif args.command == "chat":
        chat.run(provider=args.provider, model=args.model, temperature=args.temperature)
    elif args.command == "extract":
        if args.all or args.labelled:
            extract.run_batch(provider=args.provider, model=args.model, labelled=args.labelled)
            return
        if not args.email_file:
            sys.exit("Give an email file, or --all.")
        try:
            record = extract.extract_email(args.email_file, provider=args.provider, model=args.model)
        except (ModelCallFailed, OSError) as err:      # API failure or missing file
            print(f"Error: {err}", file=sys.stderr)
            sys.exit(1)
        print(json.dumps(record, indent=2, ensure_ascii=False))
    elif args.command == "accuracy":
        extract.compare_report() if args.compare else extract.accuracy_report()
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
