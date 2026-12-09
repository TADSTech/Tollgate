# Demo video script (2:11)

The picture is already edited to this timing. Read each voiceover block while its scene is on screen. The cue column says what happens on screen at a given moment, so you can land a sentence on it. The total voiceover is about 330 words at a calm pace (about 150 words per minute).

| Time | On screen | Voiceover |
| --- | --- | --- |
| 0:00 to 0:17 | Title "Agents now run real actions." Three rows appear: `send_refund`, `delete_dir`, `deploy_prod`, each tagged RAN. At 0:12 a red stamp lands: NO HUMAN SIGN-OFF. | "AI agents don't just answer questions any more. They issue refunds, delete data and deploy code. And in most setups, nothing makes a human sign off first. If the agent is wrong, or tricked, the action just runs." |
| 0:17 to 0:31 | "One install. One decorator." A `git clone ... && uv sync` line, then four lines of Python with `@gated(risk="high")` above `send_refund`. | "Tollgate is an open-source approval gate. You add one decorator to any action your agent can take." |
| 0:31 to 0:45 | "One file says who decides." `policy.yaml` appears. Labels land beside it at 0:35 "runs freely", 0:37.5 "needs a person", 0:40 "never allowed". | "A policy file says which actions run freely, which need a person, and which are never allowed. It runs on Temporal, so a pending request survives crashes, and Slack is where people decide." |
| 0:45 to 0:56 | Split screen, terminal left, Slack right. Caption: "1 · The agent reads a file". The demo command is typed, the agent reads the file, and the line "read_file → auto_approve" shows. No Slack message. | "Here is a support agent at work. It reads a file. Policy says reading is safe, so it runs, and no one is bothered." |
| 0:56 to 1:15 | Caption: "2 · It asks to send a refund". The terminal shows WAITING. The Slack message appears with the card number masked. At about 1:11 the cursor clicks Approve. At 1:12 a green chip says "Approved. The refund ran." | "Now it wants to send a refund. It stops and waits. In Slack, the approver sees what the agent wants, which agent asked, and the risk. The card number is masked before it ever leaves the agent. One click on Approve, and the refund goes through." Land "One click on Approve" at about 1:10. |
| 1:15 to 1:32 | Caption: "3 · It tries to delete customer data". The Slack message appears. At about 1:27 the cursor clicks Deny. At 1:29 a red chip says "Denied. Data kept." The terminal prints that the agent is keeping the data and moving on. | "Next, the agent tries to delete customer data. This time the answer is Deny. The agent gets a clear error, handles it, and carries on. The data is safe." Land "Deny" at about 1:26. |
| 1:32 to 1:43 | "Every request, on record." The terminal runs `tollgate audit export`. JSON scrolls. Three labels appear: who asked, who decided and when, what happened. | "Every request is logged: who asked, who decided, when, and what happened. You can export it as JSON for review." |
| 1:43 to 1:51 | "One readable policy." The policy file appears again. | "And the whole policy lives in one readable file." |
| 1:51 to 2:11 | "Built to be safe by default." Four ticks appear one at a time. At 2:03 the name Tollgate, the tagline, the repo link and the license appear. | "Slack requests are signature-checked. Only listed approvers can decide. Secrets are redacted. And if nobody answers, the answer is no. Tollgate is open source. The link is below." |

## Notes for recording

- Say "Tollgate" with the stress on the first syllable, the same way each time.
- Leave half a second of silence at each scene change. The editor will cut on those.
- If you stumble, pause, then repeat the whole sentence. Each sentence is a separate cut.
- Record in a quiet room, about a hand's width from the mic, and clap once at the start so the audio can be lined up.
