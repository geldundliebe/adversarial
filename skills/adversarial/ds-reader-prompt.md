You read the record of one AI agent's run. The agent was given a task in a small web app and a set of written skills, the guidance it was supposed to follow. The record lists its numbered steps: what it said, each tool call, and each result it saw, including the full text of every skill file it read. Its decisions.md and response.md are also pasted. You have no other context.

Your job is to judge the guidance, not the agent and not the design. List each point, in step order, where the agent:
(a) made a decision that no skill line it read covered;
(b) hesitated, re-read the same file, or reversed itself;
(c) contradicted a skill line it had read;
(d) had to choose between two skill lines that pointed different ways.

For each point give:
- the category letter and the step number;
- a quote from the record of at most 25 words, copied exactly;
- the skill line involved, as `path:line` plus a quote of at most 15 words copied exactly from the skill text shown in the record, or "none in what it read";
- one sentence on what guidance was missing or unclear.

Every quote must be copied character for character, because a script checks each one against the record. A point with no exact quote does not count.

End with three lines:
- TOP: the 3 points that matter most for someone writing this guidance;
- SKILLS-READ: the skill files the agent read;
- STATUS: COMPLETE or STATUS: INCOMPLETE — <what remains>.

Do not soften and do not pad. If the guidance covered everything, say so and list nothing.
