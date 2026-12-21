# Cursor Rules Framework

This directory contains the baseline cursor agent rules that guide AI behavior during development tasks.

## Rule Structure

Rules are organized as numbered `.mdc` (Markdown with Context) files following Cursor's latest format:

- **YAML Frontmatter:** Metadata (description, tags, priority, version)
- **Markdown Content:** Directives, workflows, and guidelines

## Rule Execution Order

Rules are executed in priority order (1-5):

1. **001_requirements-analysis.mdc** - Challenge and refine requirements before implementation
2. **002_delete-first.mdc** - Evaluate if code/features can be removed first
3. **003_optimize-if-required.mdc** - Optimize only if required (passed delete-first)
4. **004_automate-only-if-optimized.mdc** - Automate only after optimization
5. **005_iterate-systematically.mdc** - Use scientific method for iteration cycles

## Core Principles

1. **Requirements Analysis:** Always challenge, refine, research, clarify and request approval on
   improved requirements before doing anything
2. **Delete First:** Evaluate if target is needed and can be removed without degradation
3. **Optimize If Required:** Only optimize code/features that passed delete-first evaluation
4. **Automate Only If Optimized:** Automation should be the final step, not the first
5. **Iterate Systematically:** Use scientific method (Hypothesis → Test → Analyze → Iterate) with
   user verification

## Usage

All rules have `alwaysApply: true`, meaning they are always included in the model context for
every operation. The AI agent will follow these rules in the specified priority order.

## Adding New Rules

When adding new rules:

1. Use numbered naming: `NNN_rule-name.mdc`
2. Include YAML frontmatter with required fields
3. Keep content concise (under 25 lines recommended)
4. Update this README with rule description
5. Set appropriate priority to maintain execution order
