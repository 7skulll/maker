"""Quality verification for graphic carousels and articles using libs.content_kit and Pillow."""

from __future__ import annotations

from PIL import Image

from libs.content_kit import check_text_length, score_ai_style
from libs.image_kit import audit_card_density

from maker.contracts.outputs import QualityCheckItem, QualityReport
from maker.contracts.plans import ArticleOutputPlan, CarouselOutputPlan
from maker.renderers.graphics import ArticleRenderResult, CarouselRenderResult


def verify_carousel_quality(
    *,
    plan: CarouselOutputPlan,
    plan_revision: int,
    stage: str,  # "preview" | "final"
    result: CarouselRenderResult,
    expected_width: int,
    expected_height: int,
    strict_template: bool = False,
) -> QualityReport:
    checks: list[QualityCheckItem] = []
    strict = strict_template or plan.strict_template

    # 1. Page count
    count_ok = len(result.pages) == len(plan.pages)
    checks.append(
        QualityCheckItem(
            code="carousel_page_count",
            category="technical",
            severity="error" if not count_ok else "info",
            passed=count_ok,
            actual=len(result.pages),
            target=len(plan.pages),
            message=f"Rendered {len(result.pages)} of {len(plan.pages)} pages.",
        )
    )

    page_map = {p.page_id: p for p in plan.pages}
    all_text_parts: list[str] = []

    for rp in result.pages:
        pplan = page_map[rp.page_id]
        all_text_parts.append(f"{pplan.headline} {pplan.body}")

        # 2. Exact PNG dimensions
        with Image.open(rp.png_path) as im:
            w, h = im.size
        dim_ok = (w == expected_width) and (h == expected_height)
        checks.append(
            QualityCheckItem(
                code="card_dimensions",
                category="technical",
                severity="error" if not dim_ok else "info",
                passed=dim_ok,
                actual={"width_px": w, "height_px": h},
                target={"width_px": expected_width, "height_px": expected_height},
                message=f"{rp.page_id} rendered at {w}x{h}.",
                target_ref={"page_id": rp.page_id, "file": rp.png_path.name},
            )
        )

        # 3. Missing image asset check
        if rp.missing_asset:
            checks.append(
                QualityCheckItem(
                    code="missing_page_image",
                    category="technical",
                    severity="error",
                    passed=False,
                    actual=pplan.asset_id,
                    target="registered_image_asset",
                    message=f"{rp.page_id} references missing image asset '{pplan.asset_id}'.",
                    target_ref={"page_id": rp.page_id},
                )
            )

        # 4. Font fallback check
        if rp.font_fallback_used:
            checks.append(
                QualityCheckItem(
                    code="font_fallback_used",
                    category="technical",
                    severity="error" if strict else "warning",
                    passed=False,
                    actual="system_fallback",
                    target=plan.font_asset_id,
                    message=f"Requested font '{plan.font_asset_id}' was unavailable; fell back to system font.",
                    target_ref={"page_id": rp.page_id},
                )
            )

        # 5. Text overflow check (DOM + libs.content_kit length check)
        full_page_text = f"{pplan.headline}\n{pplan.body}".strip()
        len_chk = check_text_length(full_page_text, minimum=1, maximum=plan.max_chars_per_page)
        overflow = rp.dom_overflow or (len_chk["status"] == "over")
        if overflow:
            checks.append(
                QualityCheckItem(
                    code="text_overflow",
                    category="technical" if strict else "content_review",
                    severity="error" if strict else "warning",
                    passed=False,
                    actual={"dom_overflow": rp.dom_overflow, "social_count": len_chk["actual"]},
                    target={"max_chars_per_page": plan.max_chars_per_page},
                    message=f"{rp.page_id} text overflow or exceeds {plan.max_chars_per_page} chars.",
                    target_ref={"page_id": rp.page_id},
                )
            )

        # 5b. Card dead-whitespace density audit via libs.image_kit.audit_card_density
        density = audit_card_density(rp.png_path)
        if not density["passed"]:
            checks.append(
                QualityCheckItem(
                    code="card_density_audit",
                    category="content_review",
                    severity="warning",
                    passed=False,
                    actual={"span": density["span"], "bottom_dead": density["bottom_dead"], "problems": density["problems"]},
                    target={"min_span": 0.80, "max_dead_band": 0.15},
                    message=f"{rp.page_id} density audit flagged: {', '.join(density['problems'])}.",
                    target_ref={"page_id": rp.page_id, "file": rp.png_path.name},
                )
            )

    # 6. Locked copy verification across carousel
    combined = "\n".join(all_text_parts)
    missing_locked = [lc for lc in plan.locked_copy if lc and lc not in combined]
    checks.append(
        QualityCheckItem(
            code="locked_copy_preserved",
            category="technical" if strict else "content_review",
            severity="error" if (missing_locked and strict) else ("warning" if missing_locked else "info"),
            passed=len(missing_locked) == 0,
            actual={"missing": missing_locked},
            target=plan.locked_copy,
            message="All locked copy preserved across cards."
            if not missing_locked
            else f"Missing locked copy: {missing_locked}",
        )
    )

    # 7. AI-style heuristic check via libs.content_kit.score_ai_style
    ai_report = score_ai_style(combined, mode="short")
    checks.append(
        QualityCheckItem(
            code="ai_style_score",
            category="content_review",
            severity="warning" if not ai_report["passed"] else "info",
            passed=bool(ai_report["passed"]),
            actual={"total_score": ai_report["total_score"], "hit_phrases": ai_report.get("hit_phrases", [])},
            target={"max_score": 45.0},
            message=f"Short-copy AI style score={ai_report['total_score']}.",
        )
    )

    passed = all(c.passed for c in checks if c.severity == "error")
    return QualityReport(
        output_id=plan.output_id,
        plan_revision=plan_revision,
        stage=stage,  # type: ignore[arg-type]
        passed=passed,
        checks=checks,
        measurements={
            "page_count": len(result.pages),
            "cache_hits": sum(1 for p in result.pages if p.cache_hit),
        },
    )


def verify_article_quality(
    *,
    plan: ArticleOutputPlan,
    plan_revision: int,
    stage: str,
    result: ArticleRenderResult,
) -> QualityReport:
    checks: list[QualityCheckItem] = []

    if result.missing_assets:
        checks.append(
            QualityCheckItem(
                code="missing_article_asset",
                category="technical",
                severity="error",
                passed=False,
                actual=result.missing_assets,
                target=[],
                message=f"Article references missing assets: {result.missing_assets}",
            )
        )

    md_text = result.markdown_path.read_text(encoding="utf-8")
    missing_locked = [lc for lc in plan.locked_copy if lc and lc not in md_text]
    checks.append(
        QualityCheckItem(
            code="locked_copy_preserved",
            category="technical" if plan.strict_template else "content_review",
            severity="error" if (missing_locked and plan.strict_template) else ("warning" if missing_locked else "info"),
            passed=len(missing_locked) == 0,
            actual={"missing": missing_locked},
            target=plan.locked_copy,
            message="All locked copy preserved in article."
            if not missing_locked
            else f"Missing locked copy: {missing_locked}",
        )
    )

    ai_report = score_ai_style(md_text, mode="long")
    checks.append(
        QualityCheckItem(
            code="ai_style_score",
            category="content_review",
            severity="warning" if not ai_report["passed"] else "info",
            passed=bool(ai_report["passed"]),
            actual={"total_score": ai_report["total_score"], "hit_phrases": ai_report.get("hit_phrases", [])},
            target={"max_score": 45.0},
            message=f"Long-form AI style score={ai_report['total_score']}.",
        )
    )

    passed = all(c.passed for c in checks if c.severity == "error")
    return QualityReport(
        output_id=plan.output_id,
        plan_revision=plan_revision,
        stage=stage,  # type: ignore[arg-type]
        passed=passed,
        checks=checks,
        measurements={"section_count": len(plan.sections)},
    )
