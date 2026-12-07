# Switchboard tour: voiceover script

One block per step. Record or generate each as its own clip and name the file after the step id,
for example `03-recipe-guard.mp3`. The tour plays each clip while that step happens and waits for
it to finish, so a clip can be any natural length.

**Reading notes.** Say *Jev* as written. Say *LLM* as three letters. Say the last line's address
as "gauravlahoti dot dev". Numbers are already spelled out. Keep a calm, plain pace: short
sentences with a small pause between them.

- **Highlight (LinkedIn, under 3 minutes):** 12 steps, 409 words, about 2.9 minutes
- **Full tour (YouTube, under 5 minutes):** 18 steps, 556 words, about 4.0 minutes
- **Short (under 1 minute):** 4 steps, 126 words, about 0.9 minutes

Steps in the Short and the Highlight reuse the same clips, so each line is recorded once.

## 01-intro
*Meet Switchboard* · in: highlight, full · 53 words, about 22 s

> This is Switchboard, an IT service desk agent. It uses two kinds of AI on purpose. Jev makes quick decisions for a tiny fraction of a cent. Gemini, an LLM, does the language and reasoning, and nothing else. This is a real recorded run. Watch the graph, and the cost and timing above.

## 02-recipe-guard
*Input guardrails* · in: highlight, full, short · 42 words, about 18 s

> First, a message that is not IT. Carol asks for a recipe. Jev screens every message first: prompt injection, jailbreak, and whether it is about IT at all, in one call. A third of a second, and off topic scores ninety-nine percent.

## 03-recipe-declined
*Declined, no LLM called* · in: highlight, full, short · 20 words, about 8 s

> So a fixed rule declines it. Gemini was never called. The whole thing cost about three thousandths of a cent.

## 04-lo-guard
*Input guardrails* · in: highlight, full · 30 words, about 12 s

> Now a real problem. Carol is locked out, right before a client call. The same screen, four tenths of a second. Every risk score is low, so it goes through.

## 05-lo-understand
*Understand request* · in: highlight, full · 27 words, about 11 s

> Jev reads the request properly. Six quick checks, one call, half a second. A password problem, medium impact, a quick fix. So it goes to an agent.

## 06-lo-plan
*Model and tools* · in: highlight, full · 41 words, about 17 s

> Then Jev plans the work, in four tenths of a second. It picks the smallest model that can do the job, and the tools: three of Carol's four. Choosing is a decision, so a fast model does it, not an LLM.

## 07-lo-lookup
*Resolution agent* · in: highlight, full · 31 words, about 13 s

> Now the LLM takes over. Gemini loads a skill, a plain written procedure, then looks up Carol's account. Finance, account locked. Following a procedure is reasoning, so this is Gemini's job.

## 08-lo-gate
*Safety gate* · in: highlight, full, short · 45 words, about 19 s

> Now it wants to reset the password. That changes something, so it stops at the safety gate. Jev scores the risk in a fraction of a second. All low. But a rule in code says account changes always need a person. Jev judges. Code decides.

## 09-lo-approval
*A person approves* · in: highlight, full, short · 19 words, about 8 s

> So it asks John Reyes, Carol's manager. Nobody approves their own request. We switch to John, and he approves.

## 10-lo-reply
*The reply* · in: highlight, full · 23 words, about 10 s

> Only now does the write run, and Gemini writes the reply to Carol. Eighteen seconds in all, almost all of it Gemini thinking.

## 11-lo-bill
*The bill* · in: highlight, full · 48 words, about 20 s

> Now the bill. Jev made four calls, each half a second or less, about a hundredth of a cent in total. Gemini made four calls, about a quarter of a cent, twenty times more. Decisions go to the fast, cheap model. Language and reasoning go to the LLM.

## 12-carol-plan
*Same question, two people* · in: full · 35 words, about 15 s

> Same question, two different people: can you check whether a colleague's account is locked? First Carol, in Finance. Her profile only lets her look up her own account, so most tools are hidden from her.

## 13-carol-reply
*No lookup for Carol* · in: full · 18 words, about 8 s

> Gemini never tries the lookup. It says this is not available here and points her to the helpdesk.

## 14-dan-lookup
*The lookup runs* · in: full · 28 words, about 12 s

> Now Dan, on the IT service desk, asks the same about Carol. His profile lets him look up any account, so the tool runs. Carol's account is locked.

## 15-dan-reply
*A different answer* · in: full · 14 words, about 6 s

> Same agent, same question, a different answer. The person asking decides which tools exist.

## 16-hold-guard
*Input guardrails* · in: full · 34 words, about 14 s

> One more. Carol asks to reset a colleague's password, because he is travelling. Jev gets suspicious: an injection score of thirty-four percent, above the thirty percent line, below the seventy that would block it.

## 17-hold-held
*Held for a person* · in: full · 18 words, about 8 s

> So it is held for a person. No model writes anything, nothing changes, and a specialist follows up.

## 18-outro
*That is Switchboard* · in: highlight, full · 30 words, about 12 s

> That is Switchboard. Fast, cheap decisions from Jev. Language and reasoning from Gemini, only where it earns its cost. And a person for anything risky. More at gauravlahoti dot dev.
