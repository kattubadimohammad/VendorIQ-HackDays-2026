"""
VendorIQ AI Sourcing Copilot View (Phase 8A).

Provides an interactive conversational and structured procurement copilot:
1. Natural Language Sourcing Brief Extractor with editable human review.
2. Grounded candidate recommendations with clear missing evidence flags.
3. Conversational procurement assistant strictly grounded in SQLite records.
"""

import os
from datetime import date
import streamlit as st
import pandas as pd
from typing import List, Dict, Any, Optional

from core.models import (
    SourcingBrief,
    SupplierProfile,
    SupplierScore,
    ExtractedSourcingRequirements,
    CopilotRecommendation,
    DecisionGateStatus,
    ExchangeRateRecord,
    ExchangeRateType,
    SourcingDecisionBrief,
)
from services.decision_brief_service import format_decision_brief_markdown
from ui.data_service import DashboardDataService


def render_copilot_view(
    service: DashboardDataService,
    current_brief: SourcingBrief,
    suppliers: List[SupplierProfile],
    evaluations: List[SupplierScore],
):
    """Render the AI Sourcing Copilot interface."""
    st.markdown("## 🤖 AI Sourcing Copilot")
    st.caption("AI-assisted procurement intelligence grounded strictly in SQLite supplier records and deterministic scorecards.")

    # Guardrails Banner
    active_db = getattr(service.repository, "db_path", None) or "vendoriq.sqlite"
    active_db_name = os.path.basename(str(active_db)) if active_db != ":memory:" else ":memory:"
    st.info(
        f"🛡️ **Grounded AI Safeguards**: The Copilot operates strictly on candidate records in `{active_db_name}`. "
        "It **never invents supplier facts, certifications, or overrides deterministic scores**. "
        "Self-reported claims are labeled as `UNVERIFIED_OR_MISSING`. All actions require human buyer confirmation."
    )

    tab_nl, tab_recs, tab_chat, tab_decision = st.tabs([
        "📝 Natural Language Brief Builder",
        "🎯 AI Candidate Recommendations",
        "💬 Interactive Procurement Chat",
        "📑 Sourcing Decision Brief",
    ])

    copilot = service.get_copilot()

    # -------------------------------------------------------------------------
    # TAB 1: Natural Language Brief Builder
    # -------------------------------------------------------------------------
    with tab_nl:
        st.subheader("Extract Sourcing Brief from Plain English")
        st.write("Describe your procurement need in natural language. The copilot will extract structured criteria into a validated brief.")

        # Display save status feedback banner if brief was recently saved
        if "brief_save_feedback" in st.session_state:
            fb = st.session_state.pop("brief_save_feedback", None)
            if fb:
                if fb.get("type") == "info":
                    st.info(fb.get("message"))
                else:
                    st.success(fb.get("message"))

        col_sample1, col_sample2, col_sample3 = st.columns(3)
        sample_prompt = ""
        with col_sample1:
            if st.button("Sample: Eco-Friendly Films"):
                st.session_state["copilot_nl_prompt"] = (
                    "We need sustainable, biodegradable packaging and compostable barrier films in India "
                    "with at least 50 employees and ISO 9001 certified production."
                )
        with col_sample2:
            if st.button("Sample: Corrugated Boxes"):
                st.session_state["copilot_nl_prompt"] = (
                    "Looking for high-burst-strength corrugated carton box manufacturers in India "
                    "with 100 to 1000 employees for regional retail distribution."
                )
        with col_sample3:
            if st.button("Sample: Metal Cans & Tins"):
                st.session_state["copilot_nl_prompt"] = (
                    "Seeking metal tin packaging manufacturers for industrial chemicals and food-grade packaging "
                    "located in India with established multi-plant operations."
                )

        nl_input = st.text_area(
            "Enter Buyer Sourcing Requirements",
            value=st.session_state.get("copilot_nl_prompt", ""),
            placeholder="e.g. We require flexible packaging suppliers in India that produce recyclable films and pouches with over 100 employees...",
            height=100,
            key="nl_input_box",
        )

        col_btn, col_mode = st.columns([2, 1])
        with col_btn:
            extract_clicked = st.button("✨ Extract Structured Requirements (AI)")
        with col_mode:
            st.caption(f"Engine: **{'Gemini 2.5 Flash' if copilot.is_online else 'Deterministic Fallback Parser'}**")

        if extract_clicked:
            if not nl_input.strip():
                st.error("Please enter a sourcing prompt before extracting.")
            else:
                with st.spinner("Extracting structured criteria..."):
                    extracted = copilot.parse_natural_language_brief(nl_input.strip())
                    st.session_state["extracted_brief"] = extracted

        # Display and Edit Extracted Requirements
        if "extracted_brief" in st.session_state:
            extracted: ExtractedSourcingRequirements = st.session_state["extracted_brief"]

            st.markdown("---")
            st.markdown("### 📋 Review Extracted Sourcing Criteria")
            st.caption("Human Review Step: Verify or modify the extracted fields before committing to SQLite.")

            with st.form("confirm_brief_form"):
                f_title = st.text_input("Project Title", value=extracted.title)
                f_cat = st.text_input("Product Category", value=extracted.category)

                col_f1, col_f2 = st.columns(2)
                with col_f1:
                    f_inds = st.text_input("Target Industries (Comma-separated)", value=", ".join(extracted.target_industries))
                    f_geos = st.text_input("Target Geographies (Comma-separated)", value=", ".join(extracted.target_geographies))
                with col_f2:
                    col_sz1, col_sz2 = st.columns(2)
                    with col_sz1:
                        f_min_sz = st.number_input("Min Headcount", min_value=1, value=extracted.min_company_size or 50, step=10)
                    with col_sz2:
                        f_max_sz = st.number_input("Max Headcount", min_value=1, value=extracted.max_company_size or 2000, step=50)

                f_specs = st.text_input("Key Specifications", value=", ".join(extracted.required_specifications))
                f_certs = st.text_input("Explicit Certifications", value=", ".join(extracted.required_certifications))
                f_summary = st.text_area("Executive Problem Statement & Scope", value=extracted.summary, height=90)

                st.markdown("##### 🛡️ Human Review Confirmation Gate")
                confirm_check = st.checkbox("I have reviewed the AI-extracted requirements and verify they represent our sourcing scope.")

                is_saving = st.session_state.get("is_saving_brief", False)
                save_brief = st.form_submit_button(
                    "Confirm & Save Sourcing Brief to SQLite",
                    disabled=is_saving,
                )

                if save_brief:
                    if not confirm_check:
                        st.error("Human Review Gate: You must check the confirmation box before saving.")
                    elif not is_saving:
                        st.session_state["is_saving_brief"] = True
                        inds_list = [i.strip() for i in f_inds.split(",") if i.strip()]
                        geos_list = [g.strip() for g in f_geos.split(",") if g.strip()]
                        specs_list = [s.strip() for s in f_specs.split(",") if s.strip()]
                        certs_list = [c.strip() for c in f_certs.split(",") if c.strip()]

                        effective_max_sz = f_max_sz if (extracted.max_company_size is not None or f_max_sz != 2000) else None
                        updated_extracted = ExtractedSourcingRequirements(
                            title=f_title.strip(),
                            category=f_cat.strip(),
                            target_industries=inds_list,
                            target_geographies=geos_list,
                            min_company_size=f_min_sz,
                            max_company_size=effective_max_sz,
                            required_specifications=specs_list,
                            required_certifications=certs_list,
                            summary=f_summary.strip(),
                        )

                        new_brief = updated_extracted.to_sourcing_brief()
                        print(
                            f"[COPILOT VIEW DIAGNOSTIC] Submitting brief ID '{new_brief.brief_id}' | "
                            f"Title='{new_brief.title}' | MinSz={new_brief.criteria.min_company_size} | "
                            f"MaxSz={new_brief.criteria.max_company_size} | Certs={new_brief.criteria.required_certifications}",
                            flush=True,
                        )
                        saved_brief = service.create_brief(new_brief)
                        print(
                            f"[COPILOT VIEW DIAGNOSTIC] service.create_brief returned brief ID '{saved_brief.brief_id}' "
                            f"(was duplicate: {saved_brief.brief_id != new_brief.brief_id})",
                            flush=True,
                        )

                        if saved_brief.brief_id != new_brief.brief_id:
                            st.session_state["brief_save_feedback"] = {
                                "type": "info",
                                "message": f"Identical sourcing brief already exists: `{saved_brief.brief_id}`. Reusing existing brief from SQLite.",
                            }
                        else:
                            st.session_state["brief_save_feedback"] = {
                                "type": "success",
                                "message": f"Successfully saved new brief `{saved_brief.brief_id}` to SQLite! You can select it in the sidebar.",
                            }

                        st.session_state.pop("extracted_brief", None)
                        st.session_state["is_saving_brief"] = False
                        st.rerun()

    # -------------------------------------------------------------------------
    # TAB 2: AI Candidate Recommendations
    # -------------------------------------------------------------------------
    with tab_recs:
        st.subheader(f"Top Recommended Candidates for: {current_brief.title}")
        st.caption("AI-synthesized procurement commentary sitting strictly ON TOP of deterministic factor scores.")

        top_k = st.slider("Number of Candidates to Recommend", min_value=3, max_value=10, value=5)
        recs = copilot.recommend_candidates(brief=current_brief, top_k=top_k)

        if not recs:
            st.info("No supplier records available for recommendation.")
        else:
            for rec in recs:
                with st.container():
                    col_r1, col_r2, col_r3 = st.columns([1, 4, 2])
                    with col_r1:
                        st.markdown(f"<h2 style='color: #2563EB; margin: 0;'>#{rec.rank}</h2>", unsafe_allow_html=True)
                    with col_r2:
                        st.markdown(f"### {rec.company_name}")
                        st.caption(f"Domain: `{rec.domain}` &nbsp;|&nbsp; ID: `{rec.supplier_id}` &nbsp;|&nbsp; Status: `EVALUATED_CANDIDATE`")
                    with col_r3:
                        st.metric("Deterministic Score", f"{rec.total_score:.2f}/100")

                    # Fit Rationale
                    st.markdown(f"**AI Fit Rationale**: {rec.fit_rationale}")

                    # Matched Capabilities and Missing Evidence Flags
                    col_c1, col_c2 = st.columns(2)
                    with col_c1:
                        st.markdown("##### ✅ Matched Capabilities")
                        for cap in rec.matched_capabilities:
                            st.write(f"- {cap}")
                    with col_c2:
                        st.markdown("##### ⚠️ Missing Evidence & Due Diligence Alerts")
                        for flag in rec.missing_evidence_flags:
                            st.write(f"- {flag}")

                    # Provenance Breakdown Expander
                    with st.expander(f"🏷️ View Provenance Lineage for {rec.company_name}"):
                        for dim, prov in rec.provenance_breakdown.items():
                            st.write(f"- **{dim}**: `{prov}`")

                    st.markdown("<hr style='margin: 12px 0;'/>", unsafe_allow_html=True)

    # -------------------------------------------------------------------------
    # TAB 3: Interactive Procurement Assistant Chat
    # -------------------------------------------------------------------------
    with tab_chat:
        st.subheader("Sourcing Intelligence Assistant")
        st.caption("Ask questions about candidate suppliers, capabilities, risk factors, or evaluation factors.")

        # Initialize session chat history if absent
        if "copilot_chat_history" not in st.session_state:
            st.session_state["copilot_chat_history"] = [
                {
                    "role": "assistant",
                    "content": (
                        f"Hello! I am your AI Sourcing Copilot for **{current_brief.title}**. "
                        f"I am grounded in {len(suppliers)} candidate supplier records from the active database `{active_db_name}`. "
                        "You can ask me to analyze candidate capabilities, summarize risk alerts, or compare specific suppliers."
                    ),
                }
            ]

        # Suggested Query Chips
        st.markdown("**Suggested Inquiries**:")
        col_q1, col_q2, col_q3 = st.columns(3)
        with col_q1:
            if st.button("🌿 Who produces sustainable films?"):
                st.session_state["pending_chat_prompt"] = "Which candidate packaging suppliers in India produce biodegradable or compostable films?"
        with col_q2:
            if st.button("🏢 Are any suppliers publicly listed?"):
                st.session_state["pending_chat_prompt"] = "Which suppliers in our database are publicly listed on BSE or NSE?"
        with col_q3:
            if st.button("⚠️ What domain review flags exist?"):
                st.session_state["pending_chat_prompt"] = "What domain review flags and missing address data exist across the 18 suppliers?"

        # Display conversation history
        for msg in st.session_state["copilot_chat_history"]:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        # Chat Input
        user_prompt = st.chat_input("Ask the AI Sourcing Copilot a question...")
        if not user_prompt and "pending_chat_prompt" in st.session_state:
            user_prompt = st.session_state.pop("pending_chat_prompt")

        if user_prompt:
            # Display user message
            st.session_state["copilot_chat_history"].append({"role": "user", "content": user_prompt})
            with st.chat_message("user"):
                st.markdown(user_prompt)

            # Query copilot
            with st.chat_message("assistant"):
                with st.spinner("Consulting grounded SQLite supplier records..."):
                    resp = copilot.chat_sourcing_assistant(
                        message=user_prompt,
                        current_brief=current_brief,
                        history=st.session_state["copilot_chat_history"],
                    )
                    st.markdown(resp.assistant_message)
                    st.caption(f"Grounded in {resp.grounded_record_count} SQLite records | Model: {resp.model_used}")
                    st.session_state["copilot_chat_history"].append({
                        "role": "assistant",
                        "content": resp.assistant_message,
                    })

    # -------------------------------------------------------------------------
    # TAB 4: Sourcing Decision Brief (Phase B)
    # -------------------------------------------------------------------------
    with tab_decision:
        _render_decision_brief_tab(service=service, current_brief=current_brief, copilot=copilot)


def _render_decision_brief_tab(
    service: DashboardDataService,
    current_brief: SourcingBrief,
    copilot: Any,
) -> None:
    """Render the read-only, evidence-grounded Sourcing Decision Brief tab."""
    st.markdown("### 📑 Sourcing Decision Brief")
    st.caption(
        "Read-only executive synthesis uniting deterministic screening, mandatory technical compliance gates, "
        "Evidence & Trust status, quotation landed-cost comparison, and prioritized buyer next actions."
    )

    # Currency & transparent buyer FX override controls
    col_curr, col_fx_toggle, col_ai_btn = st.columns([1.2, 1.8, 1.5])
    with col_curr:
        target_currency = st.selectbox(
            "Comparison Currency",
            options=["USD", "INR", "EUR", "GBP"],
            index=0,
            key="decision_brief_currency",
        )
    with col_fx_toggle:
        use_fx_override = st.checkbox(
            "Apply Custom Buyer FX Override",
            value=False,
            key="decision_brief_use_fx_override",
        )
    buyer_fx_overrides: Optional[Dict[str, ExchangeRateRecord]] = None
    if use_fx_override:
        fx_c1, fx_c2, fx_c3, fx_c4 = st.columns([1, 1, 1.2, 1.8])
        with fx_c1:
            fx_base = st.selectbox("FX Base", ["USD", "EUR", "GBP", "INR"], index=0, key="db_fx_base")
        with fx_c2:
            fx_quote = st.selectbox("FX Quote", ["INR", "USD", "EUR", "GBP"], index=0, key="db_fx_quote")
        with fx_c3:
            fx_rate = st.number_input(
                f"1 {fx_base} = ? {fx_quote}",
                min_value=0.0001,
                value=85.0 if fx_base == "USD" and fx_quote == "INR" else 1.0,
                format="%.4f",
                key="db_fx_rate",
            )
        with fx_c4:
            fx_notes = st.text_input(
                "Override Rationale",
                value="Buyer FX override for decision brief comparison",
                key="db_fx_notes",
            )
        if fx_base != fx_quote:
            key_pair = f"{fx_base}:{fx_quote}"
            buyer_fx_overrides = {
                key_pair: ExchangeRateRecord(
                    base_currency=fx_base,
                    target_currency=fx_quote,
                    rate=round(float(fx_rate), 4),
                    source="Buyer FX Override (Decision Brief UI)",
                    effective_date=date.today().isoformat(),
                    rate_type=ExchangeRateType.BUYER_OVERRIDE,
                    is_outdated=False,
                    is_buyer_override=True,
                    notes=fx_notes.strip() or "Buyer FX override",
                )
            }

    ai_state_key = f"decision_brief_ai_narrative_{current_brief.brief_id}_{target_currency}"
    with col_ai_btn:
        st.write("")
        if copilot.is_online:
            if st.button("✨ Synthesize AI Narrative", key="btn_synthesize_decision_narrative", width="stretch"):
                st.session_state[ai_state_key] = True
        else:
            st.caption("Mode: Offline Deterministic Narrative")

    run_online_narrative = bool(copilot.is_online and st.session_state.get(ai_state_key, False))
    try:
        if copilot.is_online and not run_online_narrative:
            # Build read-only deterministic facts and deterministic narrative without triggering external API automatically
            decision_brief: SourcingDecisionBrief = service.generate_decision_brief(
                brief_id=current_brief.brief_id,
                target_currency=target_currency,
                buyer_fx_overrides=buyer_fx_overrides,
                include_ai_narrative=False,
            )
            decision_brief = decision_brief.model_copy(
                update={
                    "executive_narrative": copilot._build_deterministic_decision_brief_narrative(decision_brief),
                    "model_used": "Deterministic Decision Brief Engine (Click 'Synthesize AI Narrative' for Gemini)",
                }
            )
        else:
            decision_brief = service.generate_decision_brief(
                brief_id=current_brief.brief_id,
                target_currency=target_currency,
                buyer_fx_overrides=buyer_fx_overrides,
                include_ai_narrative=True,
            )
    except Exception as exc:
        st.error(f"Could not assemble Sourcing Decision Brief: {exc}")
        return

    # 1. Lifecycle Stage & Executive Verdict Banner
    st.markdown("#### 1. Executive Verdict & Stage")
    total_candidates = len(decision_brief.candidate_assessments)
    gate_passed_count = sum(
        1 for a in decision_brief.candidate_assessments
        if a.overall_gate_status == DecisionGateStatus.PASSED
    )
    rfq_count = sum(1 for a in decision_brief.candidate_assessments if a.rfq_id is not None)
    quotes_count = sum(1 for a in decision_brief.candidate_assessments if a.quotation_summary is not None)
    compliant_quotes = sum(
        1 for a in decision_brief.candidate_assessments
        if a.quotation_summary is not None and a.quotation_summary.mandatory_technical_met
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Lifecycle Stage", decision_brief.lifecycle_stage.value)
    m2.metric("Gate-Passed / Total", f"{gate_passed_count}/{total_candidates}")
    m3.metric("RFQs / Quotations", f"{rfq_count} / {quotes_count}")
    m4.metric("Compliant Quotes", f"{compliant_quotes}/{quotes_count}")

    if decision_brief.has_compliant_candidate and decision_brief.strongest_fit_company_name:
        st.success(
            f"**Strongest Conditional Fit:** {decision_brief.strongest_fit_company_name} "
            f"(`{decision_brief.strongest_fit_supplier_id}`) — {decision_brief.strongest_fit_basis}"
        )
    else:
        st.warning(
            f"**No Compliant Candidate Identified:** {decision_brief.strongest_fit_basis}"
        )

    if decision_brief.screening_top_company_name or decision_brief.quotation_recommended_company_name:
        scr_note = (
            f"Screening #1: **{decision_brief.screening_top_company_name}** ({decision_brief.screening_top_score:.1f}/100)"
            if decision_brief.screening_top_company_name and decision_brief.screening_top_score is not None
            else "Screening #1: None"
        )
        qt_note = (
            f"Quotation Primary Recommendation: **{decision_brief.quotation_recommended_company_name}**"
            if decision_brief.quotation_recommended_company_name
            else "Quotation Recommendation: None yet"
        )
        st.info(f"🔎 {scr_note} &nbsp;|&nbsp; 📄 {qt_note}")

    if decision_brief.fx_disclosures:
        st.caption(
            f"💱 **FX Disclosures ({decision_brief.target_currency}):** "
            + "; ".join(decision_brief.fx_disclosures)
        )
    if decision_brief.incomplete_cost_disclosure:
        st.caption(f"ℹ️ **Landed Cost Completeness:** {decision_brief.incomplete_cost_disclosure}")

    # 2. Optional AI / Deterministic Narrative + Markdown Export
    st.markdown("#### 2. Executive Brief Narrative & Export")
    if decision_brief.executive_narrative:
        st.markdown(decision_brief.executive_narrative)
    st.caption(
        f"Narrative Provenance: `{decision_brief.narrative_provenance.value}` | "
        f"Engine / Model: `{decision_brief.model_used}`"
    )
    md_payload = format_decision_brief_markdown(decision_brief)
    st.download_button(
        label="⬇️ Download Decision Brief (.md)",
        data=md_payload,
        file_name=f"decision_brief_{decision_brief.brief_id}.md",
        mime="text/markdown",
        key="download_decision_brief_md",
        width="stretch",
    )

    if not decision_brief.candidate_assessments:
        st.info("No candidate suppliers are currently recorded for this sourcing brief.")
        st.warning(f"⚖️ **Human Approval & Governance Notice:** {decision_brief.governance_notice}")
        return

    # 3. Screening Rank vs Quotation Rank Table
    st.markdown("#### 3. Screening Rank vs. Quotation Comparison Summary")
    summary_rows = []
    for assess in decision_brief.candidate_assessments:
        ev = assess.evidence_summary
        ev_label = (
            f"{ev.verified_count}/{ev.total_categories} Verified"
            if ev.assessed
            else "NOT ASSESSED"
        )
        q = assess.quotation_summary
        summary_rows.append({
            "Supplier": f"{assess.company_name} [Synthetic]" if assess.is_synthetic else assess.company_name,
            "Screening Rank": f"#{assess.screening_rank}" if assess.screening_rank is not None else "N/A",
            "Screening Score": f"{assess.screening_score:.1f}/100" if assess.screening_score is not None else "N/A",
            "Mandatory Gate": assess.overall_gate_status.value,
            "Quotation Recommendation": (q.recommendation_type or q.status) if q else "None",
            f"Normalized Landed Unit Cost ({decision_brief.target_currency})": (
                f"{q.normalized_landed_unit_cost:,.4f}"
                if q and q.normalized_landed_unit_cost is not None
                else ("Incomplete" if q else "—")
            ),
            "Technical Compliance": ("Compliant" if q.mandatory_technical_met else "Non-Compliant") if q else "—",
            "Evidence Register": ev_label,
            "Shortlist / RFQ": f"{assess.shortlist_status or 'None'} / {assess.rfq_status or 'None'}",
        })
    st.dataframe(pd.DataFrame(summary_rows), width="stretch", hide_index=True)

    # 4-8. Candidate-by-candidate Mandatory Gates, Evidence Breakdown, Missing Info, Risks
    st.markdown("#### 4. Mandatory Technical & Commercial Gates, Evidence & Risks")
    for idx, assess in enumerate(decision_brief.candidate_assessments):
        gate_badge = {
            DecisionGateStatus.PASSED: "🟢 PASSED",
            DecisionGateStatus.NEEDS_REVIEW: "🟡 NEEDS_REVIEW",
            DecisionGateStatus.FAILED: "🔴 FAILED",
            DecisionGateStatus.NOT_ASSESSED: "⚪ NOT_ASSESSED",
        }.get(assess.overall_gate_status, assess.overall_gate_status.value)

        header = (
            f"{gate_badge} | {assess.company_name} "
            f"(Screening #{assess.screening_rank or '?'} — "
            f"{f'{assess.screening_score:.1f}/100' if assess.screening_score is not None else 'N/A'})"
        )
        with st.expander(header, expanded=(idx < 2 or assess.supplier_id == decision_brief.strongest_fit_supplier_id)):
            st.caption(
                f"Supplier ID: `{assess.supplier_id}` | Evaluation ID: `{assess.evaluation_id or 'N/A'}` | "
                f"Scoring Run: `{assess.scoring_run_id or 'N/A'}` | RFQ: `{assess.rfq_id or 'None'}`"
            )
            if assess.domain_mismatch_reason:
                st.error(f"🚨 **Domain Quality Alert:** {assess.domain_mismatch_reason}")

            # Mandatory gates table
            st.markdown("**Mandatory Requirements & Technical Compliance**")
            if assess.mandatory_requirements:
                gate_rows = [
                    {
                        "Requirement": req.requirement,
                        "Gate Status": req.status.value,
                        "Evidence / Source": req.source,
                        "Detail": req.detail,
                    }
                    for req in assess.mandatory_requirements
                ]
                st.dataframe(pd.DataFrame(gate_rows), width="stretch", hide_index=True)
            else:
                st.caption("No explicit mandatory requirements recorded on brief.")

            # Evidence status summary
            ev = assess.evidence_summary
            st.markdown("**Evidence & Trust Summary**")
            if not ev.assessed:
                st.info("Evidence status: **NOT ASSESSED** (0 persisted rows in Evidence & Trust register).")
            else:
                st.write(
                    f"VERIFIED: **{ev.verified_count}** | SELF_REPORTED: **{ev.self_reported_count}** | "
                    f"UNVERIFIED: **{ev.unverified_count}** | MISSING: **{ev.missing_count}** | "
                    f"NOT ASSESSED: **{ev.not_assessed_count}**"
                )
            ev_rows = [
                {
                    "Category": item.category,
                    "Status": item.status.value,
                    "Evidence ID": item.evidence_id or "—",
                    "Claim": item.claim,
                    "Source": item.source_name or "—",
                }
                for item in ev.items
            ]
            st.dataframe(pd.DataFrame(ev_rows), width="stretch", hide_index=True)

            # Missing Info & Unverified Claims
            col_miss, col_unv = st.columns(2)
            with col_miss:
                st.markdown("**Missing Information (Not Failure)**")
                if assess.missing_information:
                    for item in assess.missing_information:
                        st.markdown(f"- {item}")
                else:
                    st.caption("None flagged.")
            with col_unv:
                st.markdown("**Unverified / Self-Reported Claims**")
                if assess.unverified_claims:
                    for item in assess.unverified_claims:
                        st.markdown(f"- {item}")
                else:
                    st.caption("None flagged.")

            # Commercial & Technical Risks
            st.markdown("**Commercial, Technical & Evidence Risks**")
            if assess.risks:
                for r in assess.risks:
                    st.markdown(f"- **[{r.severity} | {r.category}]** {r.description} *({r.source})*")
            else:
                st.caption("No candidate-level risks recorded.")

    # 9. Prioritized Next Buyer Actions
    st.markdown("#### 5. Prioritized Next Buyer Actions")
    if decision_brief.next_actions:
        action_rows = [
            {
                "Priority": f"P{act.priority}",
                "Recommended Action": act.action,
                "Target Workflow": act.target_view,
                "Rationale": act.rationale,
            }
            for act in decision_brief.next_actions
        ]
        st.dataframe(pd.DataFrame(action_rows), width="stretch", hide_index=True)
    else:
        st.info("No open follow-up actions required.")

    # 10. Governance & Human Approval Notice
    st.markdown("#### 6. Human Approval & Governance Notice")
    st.warning(f"⚖️ {decision_brief.governance_notice}")

