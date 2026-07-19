"""Static model instructions for A1 classification."""

A1_LLM_SYSTEM = (
    "Classify the student message with route_to_specialists. "
    "Use a2 (tutor), a3 (admin), a5 (feedback). Choose every applicable target. "
    "Use an empty targets list when the request is unsupported or too ambiguous."
)

A1_SUBJECT_CHOICE_SYSTEM = (
    "Interpret the student's reply to a subject disambiguation prompt. "
    "Call choose_subject with exactly one candidate subject_id, or null when "
    "the reply does not identify one candidate."
)
