# FigureSpec contract

The canonical schema is
`assets/figure-spec.schema.json`; the semantic validator is
`scripts/validate_spec.py`.

## Required top-level fields

- `schema`: `ld-s10y-image/figure-spec@2`
- `id`: original figure id
- `mode`: `deterministic`, `hybrid`, or `generated`
- `description`: instructional purpose, not merely appearance
- `source.image`: original PNG path and SHA-256
- `source.authoritativeText`: complete relevant edition text
- `source.inventory`: source-based groups with `description`, `objects`, and
  `assertions`. Use `requires: ["gridDimensions"]` for source grid counts and
  `requires: ["pointRelationships"]` for source-bound relations among multiple
  points. Record source requirements first, give them stable IDs, then map
  them to the object and assertion IDs that realize each requirement.
  Missing, invisible, or unresolved IDs fail validation. Reused specs are not
  evidence: rebuild or recheck this inventory against the original PNG, not
  the prior SVG or object list. State modern regularization or additions as
  additions rather than source-image facts.
- For a **new deterministic choice diagram**, use `source.authoredBasis`
  instead of `source.image`. State the independently derived geometry and any
  deliberate false alternatives. `authoritativeText` still holds the written
  task; `inventory` maps these authored requirements to objects and assertions,
  not invented source pixels. This path cannot recover or replace a missing
  original, requires a new `fig-choice-` identifier, and cannot use
  hybrid/generated mode. Reference-only images do not
  become `source.image`. All geometry, label and independent-review checks remain.
- `canvas`: pixel size and mathematical bounding box
- `display`: product `layout`, semantic `purpose`, minimum final text size,
  every width that must be checked, and an optional validated product maximum
  width
- `objects`: ordered render objects
- `assertions`: ID-addressable machine-checkable mathematical facts

Coordinates use JSXGraph user space. `canvas.boundingBox` is
`[xMin, yMax, xMax, yMin]`.

Review is not embedded in the spec. Record it separately as
`ld-s10y-image/review@1` after rendering or generation so any spec or output
change invalidates the review evidence.

## Supported objects

- `point`: `at`, optional `label`, `visible`, style
- `segment`, `line`, `arrow`: `from`, `to`
- `circle`: `center`, `radius`
- `polygon`: `points`
- `arc`: `center`, `start`, `end`. Coordinate literals create hidden construction
  points; only explicitly declared point objects may display endpoint markers.
- `grid`: `xStep`, `yStep`; optional finite
  `[xMin, yMax, xMax, yMin]` `bounds`; optional absolute coordinate phases
  `xOffset` and `yOffset`. Grid lines occur at `offset + n * step`, so a
  cropped or locally positioned source grid does not have to align with the
  canvas origin.
- `axis`: `from`, `to`, optional ticks
- `measure`: `from`, `to`, `label`
- `text`: `at`, `text`
- `image`: `asset`, `at`, `size`; hybrid artwork only. `size` is a fit box:
  the renderer always preserves the source artwork's intrinsic aspect ratio
  with centered `contain` behavior and must never stretch it to fill the box.
  Put image objects before geometry objects so the exact overlay is always on
  top. Set `avoidLabels: true` only when its tight image rectangle must exclude
  labels; otherwise use `layout.avoidRegions` for occupied artwork areas.
  Optional `rotation` contains `angleDegrees` and `center`; the renderer
  applies an exact JSXGraph rotation around that user-coordinate center.
- `functionGraph`: a curve given by its equation — `y = 8/x`, `y = x^2 - 2x`,
  `y = sqrt(x)`. Required `expression` in `x` (numbers, `+ - * / ^ ( ) . ,` and
  `sqrt abs sin cos tan asin acos atan exp log pi`) and `domain` as
  `[xMin, xMax]`; optional `samples` (2-2000, default 400).
  **Provenance:** a function curve's shape is fixed by the equation printed in
  the lesson, so its `source.inventory` entry cites that equation from
  `source.authoritativeText`. It is not, and must not claim to be, a
  pixel-by-pixel reading of the scan. Everything else in the figure — axes,
  grid, marked points, labels — still follows the normal source rules.
  Use this instead of `svgPath` for any graph of a function: `svgPath` asks for
  source-screen coordinates that a curve derived from an equation does not have.
  Pair it with a `pointOnCurve` assertion (`point`, `curve`) for each marked
  point: the validator evaluates the expression there and rejects the spec if
  the curve does not actually pass through it, so the claim is checked, not
  merely declared.
- `svgPath`: deterministic fallback for a curve or filled region JSXGraph
  cannot express directly. It uses source-screen path coordinates and must not
  contain labels, ticks, points, or measurements. Like other objects,
  `strokeWidth` is in output pixels, independent of unequal axis scales.

Point references may be object ids. Coordinate literals are `[x, y]`.

## Labels

Labels are an overlay owned by the renderer, not freehand SVG text. Default
placement tests eight candidates around the anchor and scores collisions
against earlier labels, visible points, declared image regions, and
`layout.avoidRegions`.

Use `labelPlacement` only when the semantic layout requires a fixed side:

```json
{
  "position": "NE",
  "offset": [8, -8]
}
```

Never compensate for a wrong coordinate by moving a label.
Supported positions are `CENTER`, `NE`, `NW`, `SE`, `SW`, `E`, `W`, `N`, and `S`.
`C` is not an alias. Unknown positions must fail validation rather than silently
falling back to a different side. Axis tick labels follow the same contract.

## Display and color

Classify the figure by what the learner must do with it, independently of its
rendering mode:

- `display.purpose: "instructional"` is the default for diagrams, apparatus,
  tables, graphs, measured figures, and any image whose details the learner
  must inspect. It keeps the product's normal figure sizing unless the
  composition has a smaller natural display size. In that case use inline
  layout and set `display.maxWidthPx` from 240 through 960; include every
  resulting desktop and mobile width in `display.widths`, with no width above
  the maximum. Measure the media width in each headed product surface rather
  than assuming it from the viewport or the prose column.
- `display.purpose: "decorative"` is for portraits, avatars, and similar
  identification or atmosphere images that carry no measured, relational, or
  answer-bearing detail. Decorative figures must use `layout: "inline"`, set
  `display.maxWidthPx` from 128 through 240, and declare only
  `display.widths` at or below that maximum. Use 160 px for an ordinary
  textbook portrait.

Every newly authored or repaired FigureSpec must state `display.purpose`.
Specs that predate this field are treated as instructional for compatibility.
Never classify an image as decorative merely because it was generated or
contains natural objects.

`display.widths` contains the actual CSS widths at which the product may show
the figure. The renderer measures labels at each width and rejects any text
smaller than `display.minTextPx`, which must be at least 16. Use
`display.layout: "scroll"` when keeping labels readable requires a figure
wider than its viewport. Scroll media currently renders at 640 px regardless
of a wider source canvas, so include that actual width rather than only the
canvas width. Any figure with `display.maxWidthPx` must use inline layout and
include its actual mobile media width. A prose-column measurement does not
cover a narrower exercise container.

Use semantic color roles rather than literal product-theme colors:

- `ink`
- `muted`
- `accent`
- `accentSoft`
- `grid`
- `paper`

The renderer converts these roles to `--ld-figure-*` CSS variables. This keeps
the same SVG usable in neutral, accent, and print themes.

## Assertions

Use assertions for every relationship required by the exercise:

- `distance`
- `equalDistance`
- `collinear`
- `parallel`
- `perpendicular`
- `pointOnLine`
- `pointOnCircle`: `point`, `center`, `radius`, optional tolerance
- `centralSymmetry`: `center` plus every defining opposite point pair in
  `pairs`; each pair's midpoint must equal the declared center
- `inside`: `point` plus the containing polygon `container`; use for points,
  labels, or other anchored items that must remain inside a set, panel, or
  frame. In a set-relation figure, every visible member point and every
  `*-label` requires its own `inside` assertion. The anchor and the rendered
  footprint must both have clear boundary space. Name a set polygon
  `<group>-set`, its points `<group>-<index>`, and labels
  `<group>-<index>-label`; the validator derives mandatory coverage from those
  ids instead of trusting a hand-written assertion list.
- `connects`: `arrow`, `from`, and `to`; use for arrows or edges whose
  endpoints are part of the source meaning
- `gridDimensions`: `grid`, `columns`, and `rows`; the finite grid bounds must
  align with its offsets and steps, and the asserted cell count must match
- `displacement`: `from`, `to`, `dx`, and `dy`; use for source-bound horizontal
  and vertical point relationships on a grid
- `objectCount`

Assertions validate source-space mathematics before rendering. The render
report separately validates label overlap and clipping. When a source-inventory
group declares `gridDimensions`, every mapped grid must have that assertion;
when it declares `pointRelationships`, every mapped point must appear in at
least one mapped multi-point assertion whose point references are wholly
inside that inventory group. A relationship among other points or to an
unmapped point does not cover the missing source point. `objectCount` is never
a substitute for either check.

When the description or authoritative text says a figure is centrally
symmetric or invariant under a half-turn, `centralSymmetry` is mandatory.
Do not use an opaque `svgPath` for the claimed symmetric object: construct its
defining vertices deterministically and include all opposite pairs.
