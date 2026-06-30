# Assignment Reference

This is a compressed English version of the professor's exam statement. It is kept only as background. For implementation context, prefer `README.md`, `architecture.md`, `agents.md`, and `critical-flows.md`.

## Original Scope

Design a conceptual multi-agent system that operates in Discord to support students and teachers during university courses. The original academic deliverable was design and modeling only: agents, roles, coordination, environment, limits, and justification. It did not require code, Discord API integration, or real LLM integration.

Discord must be treated as the system environment, not just as a UI. Channels, DMs, threads, roles, permissions, visibility, and delivery constraints define what the system can perceive and affect.

The system must support more than one course. A single example course is not enough; the design must explain how course context is resolved, how knowledge and administrative rules are isolated per course, and how cross-course leakage is avoided.

## Required Capabilities

For each enabled course, the system must support:

- Theory support: answer course-topic questions, explain at different depths, give simple examples, and summarize topics.
- Practice support: interpret assignments, explain procedures, review student progress, detect conceptual or methodological errors, identify inconsistencies, unblock work, suggest next steps, and explain partial examples.
- Programming support: analyze code sent by students, explain fragments, identify common or conceptual errors, and help unblock programming problems.
- Self-evaluation: short quizzes, comprehension checks, and formative feedback without official grades.
- Administrative orientation: answer published general course information such as dates, modality, evaluation rules, and organization; refer personal cases to teachers or institutional channels.
- Organization support: reminders, course checklists, and guidance when students feel lost.
- Student feedback for teachers: collect voluntary feedback about the course, materials, and assistant; make it available to teachers with aggregation, anonymity, moderation, and clear limits.
- Cross-session memory and pro-active follow-up: remember minimal activity between sessions by user and course, distinguish it from intra-session state, and use it to contact students later in a bounded, privacy-respecting way.

## Hard Constraints

- Do not replace teachers or formal institutional channels.
- Do not grade, approve, fail, or officially correct work.
- Do not solve complete evaluable assignments or provide final ready-to-submit solutions.
- The "no full solution" constraint applies per response; the design is not required to detect or block incremental multi-turn cheating.
- Do not provide sensitive institutional information about an individual student.
- Do not manage formal university procedures.
- Do not treat feedback as an official course evaluation or the only evaluation source.
- Do not harass users with pro-active messages or use memory in a surveillance-like way.
- Do not expose private DM content in public channels, unless the design includes explicit, consented, traceable transfer.

## Mandatory Design Requirements

The design must explicitly justify:

- which agents exist, why they exist, and why other possible agents were not chosen;
- each agent's role, responsibilities, distinctive capabilities, resources, contribution, and out-of-scope behavior;
- whether each agent is reactive, pro-active, social, and, when useful, how it maps to BDI concepts;
- why administrative orientation can be reactive while pedagogical follow-up requires pro-activity;
- which agent or mechanism acts first for typical and edge-case messages;
- how agents coordinate, delegate, share information, and avoid overlaps or gaps;
- how out-of-domain or unsupported questions are answered politely and redirected to teachers or a human channel;
- how student and teacher roles are handled in Discord;
- how student feedback reaches teachers, including aggregation, moderation, anonymity, visibility, and frequency or trigger;
- how course context is resolved and how knowledge, memory, feedback, and policies are isolated per course;
- what is stored between sessions, what is discarded, where memory lives, how agents read/write it, and how users control it;
- how pro-active contact is triggered, limited, and delivered through Discord;
- how Discord is modeled as environment through sensors, actuators, channels, roles, permissions, and visibility;
- how teacher-provided course material is added during the course through a specialized Discord channel;
- how code reaches the system from Discord, including accepted formats, size/type limits, and behavior when code is missing or unreadable;
- how privacy differs between public channels and DMs, including memory and feedback implications;
- how hallucinations, malicious use, data leakage, feedback abuse, excessive dependency, and intrusive follow-up are mitigated.

## Required Deliverables

The original design document had to include:

1. Early glossary defining at least "session" and "conversation", consistent with memory terminology.
2. Agent inventory and justification.
3. Interaction and coordination model.
4. Multi-course design.
5. Cross-session memory and follow-up design.
6. Discord environment model, including an agent-environment matrix.
7. At least three tension-focused scenarios:
   - programming help with an evaluable solution request;
   - administrative question with a personal/institutional boundary;
   - mixed or ambiguous query combining multiple fronts.
8. At least one sequence diagram for one of the required scenarios.
9. Risks, assumptions, and ethical limits.
10. Architecture self-evaluation covering:

- scalability as courses grow;
- robustness/degradation if the programming-help component fails;
- flexibility to add a new capability, such as well-being support.

## Quality Criteria

A good solution must be explicit about assumptions, justify trade-offs with multi-agent-system concepts, avoid unclear responsibility overlap, preserve privacy by channel, isolate courses, show realistic Discord interaction paths, trace code intake, and make the feedback and follow-up flows auditable without confusing them with grading or official institutional processes.
