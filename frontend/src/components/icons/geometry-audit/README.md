# Edition52 geometry audit

Measured all 2,360 variants (236 symbols, five modes, two themes), without browser or visual acceptance. Product artwork remains inline SVG.

Bounds use an expanded viewport so overflow is measurable. Sampling is 20 pixels per SVG unit (approximately 0.05-unit edge resolution). Alpha centroid is evidence of ink distribution, not a claim of perceptual balance. No clipping was detected. Broadcast tower is the only symbol with mode-dependent painted bounds; it has no correction.

## Applied translations

Only specified axes move; canvas size, path scale, strokes and authored internal spacing stay unchanged. Corrections are shared across themes/modes. Source archive files remain unchanged.

| Icon | X | Y |
|---|---:|---:|
| bank_financial_fees | 0 | -1 |
| electronics | 0 | -0.725 |
| fin_billfold | 0 | -0.9 |
| food_burger | 0 | -0.6 |
| food_grapes | 0 | 1.05 |
| food_mango | 0 | 0.65 |
| food_peach | 0 | 0.8 |
| game_controller | 0 | -0.575 |
| headphones | 0 | 0.5 |
| lifestyle | 0 | 1.3925 |
| paperclip | -0.825 | 0 |
| pencil | -0.45 | 0.45 |
| pet_care | 0 | -0.7 |
| save | 0.5 | 0 |
| trade_filled_order_finance_b_r2 | 0 | 1.275 |
| trade_market_order_finance_b_polished_r5 | -1.1 | 0 |
| trade_options_unified_r13 | 0 | -0.65 |
| ui_budget_gauge | 0 | 0.55 |
| ui_categories | 0 | -0.9 |
| ui_currency | 0.875 | 0 |
| video_timeline | 0 | 0.9 |
| wallet_horizontal_unified_stroke | 0 | -0.6 |

## Retained for composition review

These have at least a 0.5-unit bounds-center offset but are not automatically shifted. Badge families keep shared base alignment; weather and sports have multi-part or directional construction; opposing bounds/centroid signals do not justify an automatic correction. Visual acceptance is still needed to decide optical balance.

archive_box, asset_usdt_art_concept, childcare, contract_gig, dining_out, drizzle, filter, fin_collateral, fin_credit_facility_candidate_c1, fin_equity_shares_study_a1, fin_settlement_candidate_c1, fog, food, food_apple, food_pear, food_pineapple, food_ramen, ground_frost, haze, health_wellbeing, household_care, medical_care, music_note, outbox, partly_cloudy_day, partly_cloudy_night, radio, rental, snowfall, sport_badminton, sport_basketball, sport_cycling, sport_football, sport_golf, sport_polo, sport_running, sport_skiing, sport_tennis, sport_yoga, sunrise, sunset, temperature_falling, temperature_rising, thermometer, trade_stop_order_finance_b_polished_r5, transport, ui_calendar_confirm, ui_calendar_edit, ui_calendar_move, ui_calendar_move_left, ui_calendar_repeat, ui_file_csv, ui_file_json, ui_file_pdf, ui_file_python, ui_restore, ui_warning, uv_index
.

The small stop, close and chevron glyphs retain internal whitespace; they are not enlarged. No size normalization is performed.

Regenerate measurements using the repo venv: python frontend/scripts/audit-vestry-icon-geometry.py --all-variants --output /tmp/vestry-icon-geometry.json. The JSON alongside this report records every symbol, including retained ones.

After applying translations, all 220 affected theme/mode variants were remeasured: corrected axes are centered within 0.05 SVG units, dimensions stay within the 0.06-unit raster sampling tolerance, and no clipping was introduced.

## Edition59 log-out correction

Screenshot feedback identified left-heavy ink in `ui_log_out`. Its original
monochrome painted bounds are centered (X offset −0.025), while its alpha centroid is
−1.803 SVG units. A shared +1.8-unit X translation balances that ink without
changing size or strokes. The account-menu icon also occupies the same 16px
layout slot as Help while retaining a 15px canvas height. Raster measurements
remain evidence of geometry; rendered visual acceptance is separate.
