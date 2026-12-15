---
name: latex-presentation
description: LaTeX Beamer presentation layout conventions, red theme, navigation headers and footers, font selection, image sizing, and visual PDF verification. Use when editing or reviewing Beamer slide decks.
---

# LaTeX Beamer presentation conventions

- Preserve the deck's existing theme, colors, navigation headline, and footer unless the user explicitly asks to change them. When adjusting typography, set fonts and Beamer font/color templates without discarding the theme's outer theme.
- For slides with diagrams or screenshots, use `\centering` rather than the `center` environment to avoid its extra vertical spacing. Constrain images with both `width=\textwidth` and an explicit `height` below `\textheight`, plus `keepaspectratio`; reserve more vertical room on slides that also have captions or text. Tune the height to the specific deck's title, headline, and footline geometry, then verify by rendering.
- Do not consider a successful TeX exit sufficient to validate image slides. Confirm expected images are embedded (`pdfimages -list`), render every affected page, and inspect the output for overlap with headline/footline. Check the complete PDF page count and scan the build log for `Overfull \\vbox`; run `git diff --check`.
- If a slide contains both a diagram and explanatory text, size the image to leave the text visible at presentation scale. Prefer simplifying or repositioning content over allowing it to collide with the footer.
- For an evaluation section, source every metric from the report or verified test output, preserve its units and sample size, and state whether the data comes from controlled load testing or operational observations. Include material limits (small samples, untested load, or incomplete coverage) rather than implying broader accuracy or capacity claims.
- Keep presentation slides concise: use short, speakable phrases and let the presenter explain details; make diagrams/screenshots the focus on architecture and deployment slides. For problem statements and conclusions, follow the report's scope and evidence, and avoid unsupported claims or overly large body text.
- Keep a consistent font face across normal slide text and frame titles. When a requested font is available only as TeX-installed files, configure explicit font paths and verify embedded font names with `pdffonts`.
- For an evidence-based evaluation slide, preserve denominators and distinguish first-run results from repeated-run aggregates; never turn a result such as 29/30 into an absolute claim. Keep substantive metrics and limitations readable, and omit unsupported capacity or accuracy claims.
- Close a thesis-defense deck with a brief thank-you slide followed by the same title-page content for questions. Rebuild before judging footer totals, then verify the final page count and render the evaluation, thank-you, and repeated title pages.
