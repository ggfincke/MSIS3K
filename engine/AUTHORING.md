# Authoring standard

The generated Scratch project should be understandable and comfortable to edit.
Python should communicate the same game logic clearly. When the two conflict,
Scratch readability takes priority, subject to behavior and performance requirements.

## Names and script structure

- Give visible custom blocks short action phrases, such as `apply gravity` or
  `check floor collision`. Variables and lists describe what they hold. Use the
  same vocabulary across zones. Internal IDs may remain stable and technical.
- Keep assembly labels, addresses, and offsets in source references and explanatory
  comments. Use a technical visible name only when that technical concept matters
  to understanding the behavior.
- Make update scripts read as a coherent sequence of game actions. Each custom
  block owns a recognizable action, calculation, or phase.
- Extract helpers for meaningful concepts, useful reuse, or otherwise confusing
  sections. Avoid arbitrary numbered chunks and chains of trivial wrappers.
  There is no universal block-count limit.
- Keep ordinary arithmetic inline. Split expressions that are difficult to follow
  at normal editor zoom, using meaningful intermediate values with clear ownership
  and lifetime. Preserve operation order, rounding, and integer wrapping.

## Comments and arrangement

- Put explanations needed by Scratch readers in actual Scratch comments. Python
  comments alone do not meet this requirement. Explain unusual constants, execution
  order, fidelity constraints, and intentional adaptations without repeating blocks.
- Make entry scripts easy to find. Group related procedures and keep helpers near
  their callers where practical. Leave space for nested blocks and expanded comments.
- Author placement and comments in maintained sources so rebuilds reproduce them.
  Large columns alone are not sufficient navigation.

## Python generators

- Use meaningful names, recognizable steps, and functions organized around behavior.
  Translate assembly intent into game concepts and keep original symbols nearby as
  references where they help establish fidelity.
- Prefer explicit block sequences. Reading a generator should make the resulting
  Scratch structure reasonably apparent. Abstractions capture a present shared
  concept, rather than hiding block construction behind a generic framework.
- Dense comprehensions, nested closures, and compressed expressions must earn their
  complexity. Follow the project's existing comment and code-shape conventions.

## Behavior and verification

- Refactors preserve existing behavior, including update order, broadcast scheduling,
  temporary-variable ownership, warp settings, and numerical semantics. Changing
  gameplay requires a separate explicit decision.
- Do not split sprites or add broadcasts solely for visual organization. Measure
  runtime cost when restructuring affects execution, including extra procedure calls.
- Distinguish faithful translations, Scratch adaptations, and intentional gameplay
  differences. Claim exact assembly behavior only for the routine and conditions
  supported by evidence.
- Review both Python and generated blocks. Run relevant existing checks and inspect
  the affected scripts in a Scratch-compatible editor. A source check, graph comparison,
  build, or diagram alone does not establish editor readability or gameplay acceptance.
- Use existing verification by default. This standard does not authorize new tests,
  fixture changes, broad rewrites, commits, or publication.

## Scoped passes

Start with a bounded behavior and save its baseline before editing. Record the
affected symbols, generated outputs, checks, and remaining limitations. Refactor
existing code in coherent passes rather than mixing unrelated cleanup into a change.
The first reference candidate is ordinary airborne gravity, jump release, and speed
limits in `engine/player/physics.py`; it becomes an accepted example after editor review.
