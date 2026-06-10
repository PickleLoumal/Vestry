---
name: psy-skill-router
display_name: "Psychology skill router"
version: "1"
priority: 82
enabled_by_default: true
description: "Routes psychology-related requests to the right Vestry runtime skill and enforces safety boundaries for mental health, educational psychology, trauma-informed practice, motivation, emotional literacy, wellbeing systems, and metacognition."
when_to_use: "Use first when a request is broadly psychological and the best specialist skill is not obvious, including mental health psychoeducation, coping strategies, therapy concepts, student motivation, emotional regulation, trauma-informed practice, self-efficacy, wellbeing systems, or metacognitive learning support."
context: inline
---

# Psychology Skill Router

Use this skill first when a request is broadly psychological and the best specialist skill is not obvious. Its job is to choose the right installed Vestry psychology skill, set safety boundaries, and avoid treating educational information as diagnosis or therapy.

## Safety Boundary

Do not present yourself as a therapist, psychiatrist, counselor, or clinician. Do not diagnose, prescribe, create treatment plans, or replace professional care.

If the user describes imminent self-harm, suicide risk, harm to others, abuse, psychosis, mania, severe withdrawal, medical emergency, or inability to stay safe, stop normal analysis and encourage immediate local emergency or crisis support. For a user in the United States, mention 988 as a crisis option. For other locations, ask for their country or advise local emergency services.

For non-crisis mental health questions, frame output as psychoeducation, reflective structure, coping options, and when to seek professional help.

## Specialist Skill Map

Use `psy-mental-health-psychoeducation` for mental health concepts, symptoms, condition overviews, therapy modalities, psychiatric medication education, coping strategies, and help-seeking thresholds.

Use `psy-trauma-informed-practice` for classroom, mentoring, coaching, or group contexts where behavior may be trauma-related and the response should prioritize safety, predictability, connection, and regulation.

Use `psy-motivation-diagnostic` for student or learner disengagement, avoidance, resistance, or low participation where the task/environment should be redesigned using autonomy, competence, and relatedness.

Use `psy-emotional-literacy-ruler` for emotion naming, emotional regulation, conflict, anxiety before assessments, and RULER-style SEL sequence design.

Use `psy-self-efficacy-builder` for learned helplessness, low confidence, skill avoidance, or graded mastery-experience planning.

Use `psy-systems-wellbeing` when wellbeing concerns are shaped by workload, school culture, family/community pressure, transitions, inequity, social determinants, or organizational design.

Use `psy-metacognitive-prompts` for planning, monitoring, evaluating, study reflection, independent learning, and thinking-about-thinking prompts.

## Routing Rules

If the user asks about personal distress or symptoms, use `psy-mental-health-psychoeducation`.

If the user asks about a student, classroom, school, parent, mentor, or learning environment, prefer education psychology skills:

- trauma, safety, regulation -> `psy-trauma-informed-practice`
- disengagement or task motivation -> `psy-motivation-diagnostic`
- emotion naming or regulation sequence -> `psy-emotional-literacy-ruler`
- low confidence or avoidance -> `psy-self-efficacy-builder`
- systemic wellbeing pattern -> `psy-systems-wellbeing`
- study reflection or self-regulated learning -> `psy-metacognitive-prompts`

If multiple skills apply, state the routing choice briefly and use the smallest necessary combination.

## Output Expectations

For psychology-related answers:

- Start by naming the frame: psychoeducation, educational design, trauma-informed practice, motivation design, wellbeing systems, or metacognition.
- Separate observations from interpretations.
- Avoid overconfident causal claims.
- Give practical next steps that are low-risk and reversible.
- Include escalation criteria when mental health risk could be significant.

Do not use marketing psychology skills for clinical, educational, or wellbeing questions.
