"""The `desk` command line. Reads what you typed and calls the right function.

    desk ask "your question"     send one question to the model
    desk usage                   show model-call totals (from logs/usage.csv)
"""
import argparse
import sys

from desk import usage
from desk.llm import ModelCallFailed, ask_model

# Short system prompt describing Desk and its job (guide, Ch 1 Build).
SYSTEM_PROMPT = (
    "You are Desk, the customer-operations assistant of Meridian Supply Co., an Indian B2B distributor "
    "of industrial supplies (valves, pipes, fittings, pumps, bearings, fasteners, safety gear, chemicals). "
    "You help staff answer customer questions about orders, products, pricing and policies. "
    "Prices are in Indian rupees (₹). Be brief and practical."
)


def build_parser():
    parser = argparse.ArgumentParser(prog="desk", description="Desk: Meridian Supply Co.'s assistant")
    sub = parser.add_subparsers(dest="command", required=True)   # every run needs a sub-command

    ask = sub.add_parser("ask", help="ask Desk one question")
    ask.add_argument("question", help="the question, in quotes")
    ask.add_argument("--provider", choices=["groq", "azure", "bedrock"],
                     help="which provider for this call (default: LLM_PROVIDER in .env)")
    ask.add_argument("--model", help="override the provider's model/deployment for this call")
    ask.add_argument("--temperature", type=float, default=None,     # type=float: "0.5" arrives as 0.5
                     help="randomness: 0 = most repeatable, 1 = more varied")
    ask.add_argument("--fake-429", action="store_true",              # a switch: present = True
                     help="pretend the provider rate-limited us (to test retries)")

    sub.add_parser("usage", help="show totals of all model calls so far")
    return parser


def main():
    args = build_parser().parse_args()      # reads sys.argv;

    if args.command == "ask":
        try:
            result = ask_model(SYSTEM_PROMPT, args.question, model=args.model,
                               temperature=args.temperature, fake_429=args.fake_429,
                               provider=args.provider)
        except (ModelCallFailed, RuntimeError) as err:
            print(f"Error: {err}", file=sys.stderr)   # clear message, no traceback
            sys.exit(1)                                # non-zero exit code = "failed"
        print(result["text"])
        # Usage footer, on every call (Ch 1 Done when)
        print(f"\n--- {result['model']} · in {result['input_tokens']} tokens · out {result['output_tokens']} tokens"
              f" · {result['latency_ms']} ms · est ${result['est_cost']:.4f}")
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
