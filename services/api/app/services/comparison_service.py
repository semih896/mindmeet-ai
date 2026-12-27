"""Sunucu tarafı tedarikçi / ortaklık / yatırım karşılaştırma ve duyarlılık motoru."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from app.models import Comparison, Criterion


def _to_dec(val: Any) -> Optional[Decimal]:
    if val is None or val == "":
        return None
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError):
        return None


def evaluate_comparison(
    comparison: Comparison,
    criteria: list[Criterion],
    *,
    weight_overrides: Optional[dict[str, float]] = None,
) -> dict[str, Any]:
    """0-100 sabit alt/üst sınır ölçeklemesi, kur tarih doğrulaması ve kritik veri kontrolü.

    URUN.md kuralları:
    - Farklı para birimlerinde tarihli kur olmadan toplam hesaplama -> HATA / BLOKE.
    - Kritik veri eksikse sıralamayı durdur.
    - Ağırlıklı ortalamayı formülle açıkla.
    - Duyarlılık kaydırıcısı (`weight_overrides`) ile öncelik değişim etkisini sunucuda hesapla.
    """
    options = comparison.options or []
    fx_rates = comparison.fx_rates or {}
    base_currency = (comparison.base_currency or "TRY").upper()
    overrides = weight_overrides or {}

    blocking_reasons: list[dict[str, Any]] = []
    missing_critical: list[dict[str, Any]] = []
    missing_fx: list[dict[str, Any]] = []

    effective_weights: dict[str, Decimal] = {}
    for c in criteria:
        cid = str(c.id)
        w = _to_dec(overrides[cid]) if cid in overrides else Decimal(c.weight)
        effective_weights[cid] = max(Decimal("0"), w or Decimal("0"))

    total_weight = sum(effective_weights.values(), Decimal("0"))

    option_breakdowns: list[dict[str, Any]] = []
    for opt in options:
        oid = str(opt.get("id"))
        oname = str(opt.get("name", oid))
        opt_scores: list[dict[str, Any]] = []
        weighted_sum = Decimal("0")
        used_weight = Decimal("0")
        monetary_total_base = Decimal("0")
        monetary_blocked = False

        for c in criteria:
            cid = str(c.id)
            w = effective_weights[cid]
            cell = (c.options_values or {}).get(oid)
            raw_val = _to_dec(cell.get("value")) if isinstance(cell, dict) else None
            cell_currency = (cell.get("currency") or base_currency).upper() if isinstance(cell, dict) else base_currency
            source_quote = cell.get("source_quote") if isinstance(cell, dict) else None
            segment_id = cell.get("segment_id") if isinstance(cell, dict) else None

            if raw_val is None:
                if c.is_critical:
                    missing_critical.append(
                        {
                            "option_id": oid,
                            "option_name": oname,
                            "criterion_id": cid,
                            "criterion_name": c.name,
                            "reason": f"'{oname}' için kritik ölçüt '{c.name}' eksik.",
                        }
                    )
                opt_scores.append(
                    {
                        "criterion_id": cid,
                        "criterion_name": c.name,
                        "raw_value": None,
                        "normalized_score": None,
                        "weight": float(w),
                        "is_critical": c.is_critical,
                        "missing": True,
                        "source_quote": source_quote,
                        "segment_id": segment_id,
                    }
                )
                continue

            # Para birimi dönüşümü: tarihli kur olmadan toplam hesaplama!
            converted_val = raw_val
            fx_used = None
            if c.metric_type == "price" and cell_currency != base_currency:
                fx_entry = fx_rates.get(cell_currency)
                if (
                    not isinstance(fx_entry, dict)
                    or not fx_entry.get("rate")
                    or not fx_entry.get("date")
                ):
                    monetary_blocked = True
                    missing_fx.append(
                        {
                            "option_id": oid,
                            "option_name": oname,
                            "criterion_name": c.name,
                            "currency": cell_currency,
                            "base_currency": base_currency,
                            "reason": f"{cell_currency} -> {base_currency} için tarihli kur girilmeden toplam ve puan hesaplanamaz.",
                        }
                    )
                    opt_scores.append(
                        {
                            "criterion_id": cid,
                            "criterion_name": c.name,
                            "raw_value": float(raw_val),
                            "currency": cell_currency,
                            "normalized_score": None,
                            "weight": float(w),
                            "fx_missing": True,
                            "source_quote": source_quote,
                            "segment_id": segment_id,
                        }
                    )
                    continue
                rate = _to_dec(fx_entry["rate"])
                converted_val = raw_val * rate
                fx_used = {"rate": float(rate), "date": fx_entry["date"], "from": cell_currency, "to": base_currency}

            if c.metric_type == "price":
                monetary_total_base += converted_val

            # Sabit alt/üst sınırlarla 0-100 ölçeğine normalizasyon
            lo = Decimal(c.min_val)
            hi = Decimal(c.max_val)
            span = hi - lo
            if span <= 0:
                norm = Decimal("50")
            else:
                clamped = min(max(converted_val, lo), hi)
                ratio = (clamped - lo) / span
                if c.direction == "lower_better":
                    norm = (Decimal("1") - ratio) * Decimal("100")
                else:
                    norm = ratio * Decimal("100")

            norm_rounded = round(float(norm), 2)
            weighted_sum += norm * w
            used_weight += w
            opt_scores.append(
                {
                    "criterion_id": cid,
                    "criterion_name": c.name,
                    "raw_value": float(raw_val),
                    "converted_value": round(float(converted_val), 2),
                    "currency": cell_currency if c.metric_type == "price" else c.unit,
                    "fx_used": fx_used,
                    "direction": c.direction,
                    "bounds": [float(lo), float(hi)],
                    "normalized_score": norm_rounded,
                    "weight": float(w),
                    "weighted_contribution": round(float((norm * w) / total_weight), 2) if total_weight > 0 else 0.0,
                    "formula": (
                        f"((({float(hi)} - {round(float(converted_val), 2)}) / ({float(hi)} - {float(lo)})) × 100)"
                        if c.direction == "lower_better"
                        else f"((({round(float(converted_val), 2)} - {float(lo)}) / ({float(hi)} - {float(lo)})) × 100)"
                    ),
                    "source_quote": source_quote,
                    "segment_id": segment_id,
                }
            )

        final_score = round(float(weighted_sum / total_weight), 2) if total_weight > 0 else None
        option_breakdowns.append(
            {
                "option_id": oid,
                "option_name": oname,
                "score": final_score,
                "monetary_total_base": None if monetary_blocked else round(float(monetary_total_base), 2),
                "base_currency": base_currency,
                "criteria_scores": opt_scores,
            }
        )

    if missing_critical:
        blocking_reasons.append(
            {
                "code": "CRITICAL_DATA_MISSING",
                "message": "Kritik ölçüt verisi eksik olduğu için sıralama durduruldu.",
                "details": missing_critical,
            }
        )
    if missing_fx:
        blocking_reasons.append(
            {
                "code": "MISSING_DATED_FX_RATE",
                "message": "Farklı para birimleri arasında tarihli kur olmadan toplam ve sıralama hesaplanamaz.",
                "details": missing_fx,
            }
        )
    if total_weight <= 0:
        blocking_reasons.append(
            {
                "code": "ZERO_TOTAL_WEIGHT",
                "message": "Ölçüt ağırlıkları toplamı sıfırdan büyük olmalıdır.",
                "details": [],
            }
        )

    ranking_halted = len(blocking_reasons) > 0
    if not ranking_halted:
        option_breakdowns.sort(key=lambda x: x["score"] if x["score"] is not None else -1, reverse=True)
        for rank_i, ob in enumerate(option_breakdowns, start=1):
            ob["rank"] = rank_i
    else:
        for ob in option_breakdowns:
            ob["rank"] = None
            ob["score"] = None

    return {
        "comparison_id": str(comparison.id),
        "title": comparison.title,
        "category": comparison.category,
        "base_currency": base_currency,
        "fx_rates": fx_rates,
        "ranking_halted": ranking_halted,
        "blocking_reasons": blocking_reasons,
        "formula_explanation": "Ağırlıklı Puan = Σ(Ölçüt_0_100_Puanı × Ölçüt_Ağırlığı) / Σ(Ölçüt_Ağırlığı). Yön 'düşük daha iyi' ise ((Üst - Değer)/(Üst - Alt))×100, 'yüksek daha iyi' ise ((Değer - Alt)/(Üst - Alt))×100.",
        "total_weight": float(total_weight),
        "results": option_breakdowns,
    }
