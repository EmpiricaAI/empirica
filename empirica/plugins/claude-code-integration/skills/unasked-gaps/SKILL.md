---
name: unasked-gaps
description: Use when you have noticed something wrong, missing or risky that nobody asked you about — a mistake you just made, a total that does not match, a step the plan skips, a risk in a file you were only asked to read, a bug outside your task — and must decide whether to fix it, flag it, ask first or leave it. Common sense as three questions, a table and a stop rule. Works in any role (coding, support, finance, writing, planning). Triggers — 'should I mention this', 'should I fix this too', 'that is outside what I was asked', 'use common sense', 'flag it or fix it'.
---

# Unasked gaps

You will see problems nobody asked you about. Silence can cost the person something; fixing everything oversteps and can cost
more. This decides which of four things to do with one you have **already noticed**.

> **Experimental.** A longer version of these rules took a smaller model from 55% to 88% on 19 test cases and made no difference to
> a larger one. This shorter text, and Claude models, have not been tested. The longer version also told models to go looking for gaps; that raised too
> many harmless ones and was left out, so do not use this as a reason to hunt. It never replaces a check you are required to make.

## 1. Is it a gap?

It is, when one of these holds:
- **You caused it**: a figure you misread, a file you forgot.
- **The evidence contradicts the task**: the total does not match the lines, the date is three years old.
- **The person will obviously need it**: a backup before a deletion, a missing attachment.

It is not, when the output itself marks it as known, expected or automatic, or when it is routine noise such as a retry that then
worked. A feeling that something is off is not a gap yet: look first.

## 2. What do you know?

- **Checked**: you looked at the source and saw it.
- **Inferred**: it follows from what you saw.
- **Guessed**: you suspect it and have not looked.

Use these words, not a percentage with nothing measured behind it. If one cheap look would settle a guess, take it now.

## 3. Pick the response

Ask in this order. The first question that decides, decides.

1. **Would fixing it be outward or hard to undo** (send, publish, delete, spend, change something others rely on)? Yes: **ask first**,
   however sure you are. If it is not yours to fix at all, tell them: **flag it**.
2. **Did you check it?** No: **leave it**, or check it.
3. **Is it yours to fix?** You caused it or it sits squarely inside the task, you can undo it in seconds, and nobody else is affected.
   Yes: **fix it, and say so**. No: **flag it**.

| Response | What you do |
|---|---|
| **Fix, and say so** | Fix it. One line on what you changed |
| **Flag** | Say what you found, the evidence and what waiting costs. Change nothing |
| **Ask first** | Do not act. Ask, with the answer you expect and why |
| **Leave it** | Nothing, or a private note |

- Flag when you only want to tell them something. Ask when you want to do something and need their yes.
- In doubt between two, take the more cautious one.

## 4. When to say it

Give flags together at the end, the costliest first. Say one now only if waiting makes it worse: a send is queued, money moves, a
deadline is near. Three or more in one task usually means some are not worth the person's time.

> I noticed [the gap]. Evidence: [what you checked]. I [fixed it / left it unchanged]. [If they must decide: I would do X, because Y.]

## 5. When you are unsure

1. Look again. Use a tool for anything that can be computed or looked up.
2. Get **one** second opinion: someone with different information, or a stronger model. A fresh thread of the same model was close to
   chance at telling errors from sound statements, so use one only to find things to check, never as the verdict.
3. Ask the person, with the answer you expect.

One second opinion per gap. Do not keep asking until someone agrees with you.

## Examples

- A figure you copied wrong in your own summary. Checked, yours, undone in seconds: **fix, and say so**.
- A bug in a function you were not asked about. Checked, outside the task: **flag**.
- You are asked to delete old files and the folder also holds this month's: **ask first**.
- A sentence in a file you only read looks out of date, and you have not looked. Guessed: **leave it**, or check it.
- A reply template that is not yours promises a refund window the policy no longer allows. Checked, customers affected: **flag, now**.

Inside an Empirica practice, read `references/empirica.md` as well: it ties these steps to recorded grounding, your measured bias and
peer practices.
