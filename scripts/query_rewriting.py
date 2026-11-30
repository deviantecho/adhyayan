"""The production query-rewrite prompt, shared with evaluation."""


def rewrite_prompt(question, history):
    history_text = "".join(f"{m['role']}: {m['content']}\n" for m in history[-6:])
    return f"""
Previous Conversation:

{history_text}

Current Question:

{question}

Rewrite the current question into a complete standalone question.

Only return the rewritten question.
"""
