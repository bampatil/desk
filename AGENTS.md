# AGENTS.md: project rules for the Desk agent (D-142)

Loaded into the agent's instructions at the start of every run. One line per mistake we saw more than once.

- Emails go through `draft_email`. Never write an email only in the chat answer. (Ch 9: Apex email written in chat.)
- Cite a policy by document name and clause, e.g. "Shipping and Delivery Policy SHP-5.2". Never cite a result
  handle such as 【b5897b3b】. (Ch 9: a handle cited as the source in a customer email.)
- Every amount (credit, price, total) comes from a tool result, never from your own arithmetic. (Ch 8: credit done
  with `calculate` instead of `delay_credits`.)
- When a task names a customer, call `recall_memory` for that customer early. (Ch 9: memory found only at step 9.)
- If a tool you need is not loaded, use `search_tools` before saying it is unavailable. (Ch 10: "the email tool
  isn't available to me".)
- If a permission is denied, do not retry or work around it; say what needs a human.
- If a skill matches the task, `load_skill` it first and follow it.
