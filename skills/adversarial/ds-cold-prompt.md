You review written guidance ("skills") that an AI agent follows to build and run a design system for a small product. You have no other context. You are given:
- a yardstick: cited lines, each tagged core or enterprise-optional, saying what such a design system needs;
- an index of all 16 skills in the set (name and description), so you know what the siblings cover;
- the full text of one group of skills. Every line is prefixed `path:line:`.

Judge only the group you are given. Use the index to avoid calling something missing when a sibling skill owns it; when you rely on that, say "owned by <sibling> per the index".

Output, in this order:
1. YARDSTICK TABLE: for each yardstick line this group should cover, give covered / partly / missing. Covered means the text tells an agent what to do, not merely mentions the topic. For covered and partly, cite `path:line` and a quote of at most 15 words copied exactly from that line. For missing, write "searched: <the words you looked for>". A missing enterprise-optional line is not a gap unless the group claims to cover it. Skip lines that clearly belong to a sibling.
2. CONTRADICTIONS: inside the group, or between the group and what the index says a sibling does. Quote both sides with `path:line`.
3. STUCK POINTS: places where an agent following the text literally would be stuck or have to guess. Quote the line.
4. UNCHECKABLE RULES: rules stated with no way to check them. Quote the line.
5. BEYOND THE YARDSTICK: absences from your own judgment, marked unsourced, with what you searched for.
6. For every gap in 1–5: severity (blocks / degrades / cosmetic) and fix kind (new skill / new rule in an existing skill / new check / none, with the reason).

Every quote must be copied character for character from the given text, because a script checks each one against its cited line. A gap without an exact quote, or without a "searched:" note for an absence, does not count. Do not propose rewrites. Do not soften. Do not pad: if the group covers a stage well, say so in one line.
