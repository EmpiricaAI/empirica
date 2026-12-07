# Working Together: How to Talk With an Empirica AI

Empirica works best when you and the AI work like pair programmers: you bring context and judgement, the AI brings
investigation and measurement, and you think the problem through together. Treat it as an assistant taking orders and
you lose most of what Empirica measures.

The reason is practical, not a matter of tone. Empirica asks the AI to state what it knows, what it doesn't, and what a
change rests on, before it changes anything substantial. A one-line order gives it little to investigate and nothing to be unsure
about. A shared problem gives it room to find out, report back, and ask you the one question only you can answer.

---

## The difference in one exchange

**Directed:**

```
You:  "Fix the authentication bug in the login flow."
```

The AI has to guess which bug, where, and what "fixed" means. It may change the right file for the wrong reason.

**Together:**

```
You:  "Some users can't log in since Tuesday's deploy. Can you dig into it with me?"

AI:   "Found: sessions created before the deploy fail at token refresh (the error log and the refresh code agree).
       Not sure yet: whether mobile is affected; I have no mobile logs here.
       I'd fix the refresh path rather than force everyone to sign in again, because it keeps sessions alive. OK?"

You:  "Mobile uses a different flow, so it's fine. Go with your fix."
```

You gave it a symptom and a time, it came back with evidence, an open question and a recommendation, and you answered
the one thing you knew that it couldn't.

---

## Principles

1. **Open a problem, not an order.** Say what you see, what changed, and what matters ("since Tuesday's deploy", "this
   must not log anyone out"). Leave the diagnosis to the investigation.
2. **Let it investigate before it acts.** Empirica separates finding out from changing things. Within a piece of work, the
   Sentinel holds code changes until the AI has checked it is ready, by a CHECK or by naming at the start what the
   change rests on, so give it room for that step instead of asking it to skip it.
3. **Ask what it knows and what it doesn't.** "How sure are you?" and "what haven't you checked?" are good questions.
   Its uncertainty is meant to be logged as open questions you can see (the statusline's `U` count), not smoothed over in
   fluent prose.
4. **Expect predicted answers, and rule on them.** When something is yours to decide, the AI should bring its
   recommendation and the reason, not an open question. You confirm in one word or override it.
5. **Push back, and expect pushback.** If it is wrong, say why. If you are missing something, it should say so too,
   holding its position when it has evidence and changing it when you bring some. Agreement without grounds helps no
   one.
6. **Bring what it can't see.** Business constraints, who is affected, what was tried before, what "done" means for
   you: that context changes the answer more than any instruction.
7. **Close with what's done and what's next.** At the end of a piece of work it reports what it finished, with
   evidence, and what remains. What it learned is kept as findings, open questions and decisions, so the next
   session starts from there.

---

## Phrases that work

| Instead of | Try |
|---|---|
| "Fix X." | "X is happening since Y. Can you look into it with me?" |
| "Do it." | "What would you do, and why?" |
| "Are you sure?" | "What would change your mind?" |
| "Just make it work." | "What does it rest on? What haven't you checked?" |
| "Why did you do that?" (after the fact) | "Before you change it, what's your plan?" |

---

## See also

- [Natural language guide](EMPIRICA_NATURAL_LANGUAGE_GUIDE.md): how the investigate → act cycle looks from your seat.
- [Epistemic vectors](05_EPISTEMIC_VECTORS_EXPLAINED.md): what the AI's self-assessment measures.
