"""The `desk` command line. Reads what you typed and calls the right function.

    desk ingest                  load the policies into the vector store (safe to re-run)
    desk ask "task"              the agent: works step by step with tools until done or a limit (--debug: full trace)
    desk chat                    interactive chat with memory
    desk extract <email file>    email → structured OrderRequest JSON  (--all: all 30 → results.jsonl)
    desk accuracy                score results.jsonl against the 15 hand labels
    desk usage                   show model-call totals (from logs/usage.csv)
"""
import argparse
import json
import sys

from desk import agent, chat, extract, rag, usage
from desk.llm import ModelCallFailed
from desk.tools import ROOT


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
    ask.add_argument("question", nargs="?", help="the question, in quotes (leave out with --resume)")
    ask.add_argument("--mode", choices=["read-only", "ask-on-write", "auto"],
                     help="permission mode (default: the one in permissions.json)")          # Ch 10 (D-135)
    ask.add_argument("--resume", metavar="SESSION_ID", help="continue a killed run (id = logs/sessions/<id>.jsonl)")
    ask.add_argument("--fake-429", action="store_true",              # a switch: present = True
                     help="pretend the provider rate-limited us (to test retries)")
    ask.add_argument("--debug", action="store_true", help="also print the full trace (every tool result)")
    ask.add_argument("--plan", action="store_true", help="give the agent a write_plan tool (plan first, then work)")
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
    # Ch 11: durable refund workflow (D-144)
    rf = sub.add_parser("refund", help="start the refund workflow for one customer request")
    rf.add_argument("request", help="the customer's request, in quotes")
    ap = sub.add_parser("approve", help="approve a workflow waiting for approval")
    ap.add_argument("run_id")
    ap.add_argument("--amount", type=float, help="approve a different amount (₹, incl. GST)")
    ap.add_argument("--by", default="manager", help="who approved")
    rj = sub.add_parser("reject", help="reject a workflow waiting for approval")
    rj.add_argument("run_id")
    rj.add_argument("--by", default="manager")
    for name, text in [("wf-resume", "continue a workflow after a crash"), ("timeline", "print a run's history")]:
        sub.add_parser(name, help=text).add_argument("run_id")
    sub.add_parser("runs", help="list workflow runs")
    au = sub.add_parser("audit", parents=[model_opts], help="Ch 12: multi-agent audit of all orders")
    ev13 = sub.add_parser("eval", parents=[model_opts], help="Ch 13: scorecard; exit 1 below --min-pass")
    ev13.add_argument("--trials", type=int, default=3)
    ev13.add_argument("--min-pass", type=float, default=0.8)
    return parser


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # first: --help prints inside parse_args (₹, ‑, →)
    args = build_parser().parse_args()      # reads sys.argv

    if args.command == "ask":
        if not args.question and not args.resume:
            sys.exit("Give a question, or --resume SESSION_ID.")
        try:                                           # Ch 7: the agent loop (D-112); one line per step as it runs
            run = agent.run(args.question, plan=args.plan, mode=args.mode, resume=args.resume, model=args.model,
                            temperature=args.temperature, fake_429=args.fake_429, provider=args.provider)
        except ModelCallFailed as err:
            print(f"Error: {err}", file=sys.stderr)   # clear message, no traceback
            sys.exit(1)                                # non-zero exit code = "failed"
        print(f"\n{run['answer']}")
        # Usage footer for the whole run (Ch 1 Done when), and where the full trace is
        print(f"\n--- stopped by: {run['stopped_by']} · {run['steps']} steps · in {run['input_tokens']:,} tokens"
              f" · out {run['output_tokens']:,} tokens · {run['seconds']} s · trace: {run['trace_file']}"
              f" · session: {run['session']}")
        if args.debug:                                 # full trace: every tool result, untrimmed
            print(open(ROOT / run["trace_file"], encoding="utf-8").read())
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
    elif args.command in ("refund", "approve", "reject", "wf-resume", "timeline", "runs"):
        from desk import workflow, tools
        try:
            if args.command == "refund":
                out = workflow.start(args.request)
            elif args.command == "approve":
                out = workflow.decide(args.run_id, True, args.amount, args.by)
            elif args.command == "reject":
                out = workflow.decide(args.run_id, False, by=args.by)
            elif args.command == "wf-resume":
                out = workflow.advance(args.run_id)
            elif args.command == "runs":
                for r in workflow.runs():
                    print(f"{r['run_id']}  {r['status']:<18} {r['request'][:60]}")
                return
            else:
                for e in workflow.timeline(args.run_id):
                    print(f"{e['at']}  {e['step']:<15} {e['status']:<9} {e['detail'][:110]}")
                return
        except (tools.ToolError, ModelCallFailed) as err:
            sys.exit(f"Error: {err}")
        print(json.dumps(out, indent=2, ensure_ascii=False))
    elif args.command == "eval":
        from desk import evals
        opts = {k: v for k, v in {"provider": args.provider, "model": args.model}.items() if v}
        evals.run(args.trials, args.min_pass, opts)
    elif args.command == "audit":
        from desk import multiagent
        opts = {k: v for k, v in {"provider": args.provider, "model": args.model}.items() if v}
        out = multiagent.run(opts)
        print()
        print(out.pop("summary"))
        print(json.dumps(out, indent=2, ensure_ascii=False))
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
