"""Purchase order upload, creation, review, editing, submission, and PDF access routes."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from models import POActionHistory, POLineItem, PurchaseOrder, User, db, utc_now
from services.admin_service import soft_delete_draft_po
from services.authorization import (
    AuthorizationError,
    approver_acted_on_po,
    get_authorized_po_for_creator_mutation,
    get_authorized_po_for_view,
    login_required_api,
    login_required_page,
    require_creator_role,
)
from services.llm_extractor import DEFAULT_NVIDIA_TEXT_LLM_MODEL
from services.ocr_service import (
    DEFAULT_OCR_TIMEOUT_SECONDS,
    is_nvidia_ocr_configured,
)
from services.pdf_parser import (
    PDFUploadError,
    extract_po_with_nvidia_ocr,
    parse_po_pdf,
)
from services.spa import render_react_spa, should_serve_react_spa
from services.storage import StorageError, StorageService
from services.validation import (
    format_date_ddmmyyyy,
    format_inr,
    format_timestamp_ist,
    normalize_po_number,
    normalize_vendor_name,
    paise_to_inr_str,
    parse_date_to_iso,
    parse_money_to_paise,
    parse_quantity,
)
from services.workflow import (
    DuplicatePOError,
    ValidationException,
    evaluate_po_validation,
    submit_po,
    update_po_contents,
)

po_bp = Blueprint("po", __name__)


def _storage_service() -> StorageService:
    return StorageService(current_app.config)


_EXTRACTION_METHOD_LABELS = {
    "text_layer": "Text Layer — PyMuPDF",
    "nvidia_ocr": "AI OCR — NVIDIA Nemotron",
    "nvidia_ocr_llm": "AI OCR + LLM — NVIDIA Nemotron",
    "ocr": "AI OCR — NVIDIA Nemotron",
    "manual": "Manual Entry",
}


def serialize_po(po: PurchaseOrder, viewer: User | None = None) -> dict[str, Any]:
    """Serialize a PurchaseOrder, line items, validation report, and audit history."""
    report = evaluate_po_validation(po)
    is_owner = viewer is not None and po.creator_id == viewer.id
    can_edit = bool(viewer and viewer.is_creator and is_owner and po.status in ("DRAFT", "REJECTED"))
    can_submit = bool(can_edit and report.can_submit)
    can_decide = bool(
        viewer and viewer.is_approver and not is_owner and po.status == "SUBMITTED"
    )
    return {
        "id": po.id,
        "po_number": po.po_number,
        "po_date": po.po_date.isoformat() if po.po_date else None,
        "po_date_display": format_date_ddmmyyyy(po.po_date),
        "vendor_name": po.vendor_name,
        "document_total_paise": po.document_total_paise,
        "document_total_inr": paise_to_inr_str(po.document_total_paise)
        if po.document_total_paise is not None
        else None,
        "document_total_formatted": format_inr(po.document_total_paise),
        "status": po.status,
        "creator_id": po.creator_id,
        "creator_username": po.creator.username if po.creator else None,
        "original_filename": po.original_filename,
        "has_pdf": bool(po.original_pdf_storage_path),
        "extraction_method": po.extraction_method,
        "extraction_method_label": _EXTRACTION_METHOD_LABELS.get(
            po.extraction_method, po.extraction_method
        ),
        "ocr_configured": is_nvidia_ocr_configured(current_app.config),
        "has_cached_ocr": bool(po.ocr_cached_text),
        "extracted_json": {
            "po_number": po.po_number,
            "po_date": format_date_ddmmyyyy(po.po_date) or None,
            "vendor_name": po.vendor_name,
            "document_total": (
                round(po.document_total_paise / 100.0, 2)
                if po.document_total_paise is not None
                else None
            ),
            "line_items": [
                {
                    "sku": li.sku,
                    "item_name": li.description,
                    "count": float(li.quantity),
                    "unit_price": round(li.unit_price_paise / 100.0, 2),
                    "line_total": round(li.line_total_paise / 100.0, 2),
                }
                for li in po.line_items
            ],
        },
        "created_at": po.created_at.isoformat() if po.created_at else None,
        "updated_at": po.updated_at.isoformat() if po.updated_at else None,
        "updated_at_ist": format_timestamp_ist(po.updated_at),
        "line_items": [
            {
                "id": li.id,
                "position": li.position,
                "sku": li.sku,
                "description": li.description,
                "quantity": str(li.quantity),
                "unit_price_paise": li.unit_price_paise,
                "unit_price_inr": paise_to_inr_str(li.unit_price_paise),
                "line_total_paise": li.line_total_paise,
                "line_total_inr": paise_to_inr_str(li.line_total_paise),
            }
            for li in po.line_items
        ],
        "validation": report.to_dict(),
        "action_history": [
            {
                "id": h.id,
                "action": h.action,
                "actor_id": h.actor_id,
                "actor_username": h.actor.username if h.actor else None,
                "remark": h.remark,
                "server_timestamp": h.server_timestamp.isoformat() if h.server_timestamp else None,
                "server_timestamp_ist": format_timestamp_ist(h.server_timestamp),
            }
            for h in po.action_history
        ],
        "permissions": {
            "can_edit": can_edit,
            "can_delete": bool(can_edit and po.status == "DRAFT" and not po.is_deleted),
            "can_submit": can_submit,
            "can_approve": can_decide,
            "can_reject": can_decide,
            "self_approval_blocked": bool(
                viewer and viewer.is_approver and is_owner and po.status == "SUBMITTED"
            ),
        },
    }


def _extract_form_line_items(form) -> list[dict[str, Any]]:
    skus = form.getlist("item_sku[]")
    descs = form.getlist("item_description[]")
    qtys = form.getlist("item_quantity[]")
    units = form.getlist("item_unit_price[]")
    totals = form.getlist("item_line_total[]")

    count = max(len(skus), len(descs), len(qtys), len(units), len(totals), 0)
    rows: list[dict[str, Any]] = []
    for i in range(count):
        sku = (skus[i] if i < len(skus) else "").strip()
        desc = (descs[i] if i < len(descs) else "").strip()
        qty = (qtys[i] if i < len(qtys) else "").strip()
        unit = (units[i] if i < len(units) else "").strip()
        total = (totals[i] if i < len(totals) else "").strip()
        if not any((sku, desc, qty, unit, total)):
            continue
        rows.append(
            {
                "sku": sku,
                "description": desc,
                "quantity": qty,
                "unit_price": unit,
                "line_total": total,
            }
        )
    return rows


def _create_po_from_upload(user: User, file_storage) -> tuple[PurchaseOrder, str | None]:
    """Validate uploaded PDF, parse text layer, upload to private storage, and persist DRAFT PO."""
    require_creator_role(user)
    if file_storage is None or not file_storage.filename:
        raise PDFUploadError("Please select a PDF file to upload.")

    pdf_bytes = file_storage.read()
    max_bytes = current_app.config["MAX_CONTENT_LENGTH"]
    extracted = parse_po_pdf(pdf_bytes, max_bytes=max_bytes)

    # Check global PO number duplicate before uploading object to storage (DB constraint still authoritative)
    if extracted.po_number:
        existing_id = db.session.execute(
            select(PurchaseOrder.id).where(PurchaseOrder.po_number == extracted.po_number)
        ).scalar_one_or_none()
        if existing_id is not None:
            raise DuplicatePOError(extracted.po_number)

    storage = _storage_service()
    object_path = storage.generate_object_path()
    storage.upload_pdf(pdf_bytes, object_path)

    now = utc_now()
    po = PurchaseOrder(
        po_number=extracted.po_number,
        po_date=extracted.po_date,
        vendor_name=extracted.vendor_name,
        document_total_paise=extracted.document_total_paise,
        status="DRAFT",
        creator_id=user.id,
        original_pdf_storage_path=object_path,
        original_filename=file_storage.filename[:255],
        extraction_method=extracted.extraction_method,
        created_at=now,
        updated_at=now,
    )

    try:
        db.session.add(po)
        db.session.flush()
        for idx, item in enumerate(extracted.line_items, start=1):
            db.session.add(
                POLineItem(
                    po_id=po.id,
                    position=idx,
                    sku=item.sku,
                    description=item.description or "",
                    quantity=item.quantity if item.quantity is not None else Decimal("0"),
                    unit_price_paise=item.unit_price_paise if item.unit_price_paise is not None else 0,
                    line_total_paise=item.line_total_paise if item.line_total_paise is not None else 0,
                )
            )
        db.session.commit()
        db.session.expire_all()
    except IntegrityError as exc:
        db.session.rollback()
        storage.delete_pdf(object_path)
        if extracted.po_number:
            raise DuplicatePOError(extracted.po_number) from exc
        raise
    except Exception:
        db.session.rollback()
        storage.delete_pdf(object_path)
        raise

    db.session.expire_all()
    saved_po = get_authorized_po_for_view(user, po.id)
    return saved_po, extracted.notice


def _query_dashboard_pos(user: User, q: str, status_filter: str) -> dict[str, Any]:
    my_pos: list[PurchaseOrder] = []
    queue_pos: list[PurchaseOrder] = []
    decided_pos: list[PurchaseOrder] = []

    base_opts = (
        selectinload(PurchaseOrder.creator),
        selectinload(PurchaseOrder.line_items),
        selectinload(PurchaseOrder.action_history).selectinload(POActionHistory.actor),
    )

    search_term = (q or "").strip()

    def _apply_search(stmt):
        if search_term:
            like = f"%{search_term}%"
            stmt = stmt.where(
                or_(
                    PurchaseOrder.po_number.ilike(like),
                    PurchaseOrder.vendor_name.ilike(like),
                )
            )
        return stmt

    status_counts = {"DRAFT": 0, "SUBMITTED": 0, "APPROVED": 0, "REJECTED": 0}

    if user.is_creator:
        all_mine = (
            db.session.execute(
                select(PurchaseOrder)
                .options(*base_opts)
                .where(
                    PurchaseOrder.creator_id == user.id,
                    PurchaseOrder.is_deleted.is_(False),
                )
                .order_by(PurchaseOrder.updated_at.desc(), PurchaseOrder.id.desc())
            )
            .scalars()
            .all()
        )
        for po in all_mine:
            if po.status in status_counts:
                status_counts[po.status] += 1

        mine_stmt = _apply_search(
            select(PurchaseOrder)
            .options(*base_opts)
            .where(
                PurchaseOrder.creator_id == user.id,
                PurchaseOrder.is_deleted.is_(False),
            )
        )
        if status_filter and status_filter != "ALL":
            mine_stmt = mine_stmt.where(PurchaseOrder.status == status_filter)
        mine_stmt = mine_stmt.order_by(PurchaseOrder.updated_at.desc(), PurchaseOrder.id.desc())
        my_pos = db.session.execute(mine_stmt).scalars().all()

    if user.is_approver:
        q_stmt = _apply_search(
            select(PurchaseOrder)
            .options(*base_opts)
            .where(
                PurchaseOrder.status == "SUBMITTED",
                PurchaseOrder.is_deleted.is_(False),
            )
            .order_by(PurchaseOrder.updated_at.asc(), PurchaseOrder.id.asc())
        )
        queue_pos = db.session.execute(q_stmt).scalars().all()

        decided_stmt = _apply_search(
            select(PurchaseOrder)
            .options(*base_opts)
            .join(POActionHistory, POActionHistory.po_id == PurchaseOrder.id)
            .where(
                POActionHistory.actor_id == user.id,
                POActionHistory.action.in_(("APPROVE", "REJECT")),
                PurchaseOrder.status.in_(("APPROVED", "REJECTED", "SUBMITTED")),
                PurchaseOrder.is_deleted.is_(False),
            )
            .distinct()
            .order_by(PurchaseOrder.updated_at.desc(), PurchaseOrder.id.desc())
        )
        decided_pos = db.session.execute(decided_stmt).scalars().all()

    return {
        "my_pos": my_pos,
        "queue_pos": queue_pos,
        "decided_pos": decided_pos,
        "status_counts": status_counts,
    }


@po_bp.get("/")
def index():
    if should_serve_react_spa():
        return render_react_spa()
    if getattr(g, "current_user", None) is None:
        return redirect(url_for("auth.login_page"))
    return redirect(url_for("po.dashboard"))


@po_bp.get("/dashboard")
@login_required_page
def dashboard():
    if should_serve_react_spa():
        return render_react_spa()
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "ALL").strip().upper()
    if status_filter not in ("ALL", "DRAFT", "SUBMITTED", "APPROVED", "REJECTED"):
        status_filter = "ALL"

    data = _query_dashboard_pos(g.current_user, q, status_filter)
    return render_template(
        "dashboard.html",
        user=g.current_user,
        q=q,
        status_filter=status_filter,
        my_pos=data["my_pos"],
        queue_pos=data["queue_pos"],
        decided_pos=data["decided_pos"],
        status_counts=data["status_counts"],
    )


@po_bp.post("/pos/upload")
@login_required_page
def upload_po_page():
    try:
        require_creator_role(g.current_user)
        file_storage = request.files.get("file")
        po, notice = _create_po_from_upload(g.current_user, file_storage)
        if notice:
            flash(notice, "warning")
        else:
            flash("PDF uploaded and extracted into a DRAFT purchase order for review.", "success")
        return redirect(url_for("po.review_po_page", po_id=po.id))
    except AuthorizationError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("po.dashboard")), exc.status_code
    except (PDFUploadError, DuplicatePOError, StorageError) as exc:
        flash(str(exc), "danger")
        return redirect(url_for("po.dashboard"))


@po_bp.post("/pos/create-manual")
@login_required_page
def create_manual_po_page():
    try:
        require_creator_role(g.current_user)
        now = utc_now()
        po = PurchaseOrder(
            po_number=None,
            po_date=None,
            vendor_name=None,
            document_total_paise=None,
            status="DRAFT",
            creator_id=g.current_user.id,
            original_pdf_storage_path=None,
            original_filename=None,
            extraction_method="manual",
            created_at=now,
            updated_at=now,
        )
        db.session.add(po)
        db.session.commit()
        flash("Created a blank manual DRAFT purchase order.", "info")
        return redirect(url_for("po.review_po_page", po_id=po.id))
    except AuthorizationError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("po.dashboard")), exc.status_code


@po_bp.get("/pos/<int:po_id>/review")
@login_required_page
def review_po_page(po_id: int):
    if should_serve_react_spa():
        return render_react_spa()
    po = get_authorized_po_for_creator_mutation(g.current_user, po_id)
    report = evaluate_po_validation(po)
    return render_template(
        "po_review.html",
        user=g.current_user,
        po=po,
        report=report,
        po_data=serialize_po(po, g.current_user),
    )


@po_bp.post("/pos/<int:po_id>/save")
@login_required_page
def save_po_page(po_id: int):
    action = request.form.get("action", "save")
    po_number = request.form.get("po_number")
    po_date = request.form.get("po_date")
    vendor_name = request.form.get("vendor_name")
    document_total = request.form.get("document_total")
    raw_lines = _extract_form_line_items(request.form)

    try:
        po, report = update_po_contents(
            g.current_user,
            po_id,
            po_number=po_number,
            po_date=po_date,
            vendor_name=vendor_name,
            document_total=document_total,
            raw_line_items=raw_lines,
        )
        if action == "submit":
            submit_po(g.current_user, po_id, remark=request.form.get("submit_remark"))
            flash("Purchase order validated and submitted for Finance approval.", "success")
            return redirect(url_for("po.detail_po_page", po_id=po_id))
        if report.is_valid:
            flash("Draft saved. All checks passed — ready to submit.", "success")
        else:
            flash("Draft saved, but validation issues remain before submission.", "warning")
        return redirect(url_for("po.review_po_page", po_id=po.id))
    except DuplicatePOError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("po.review_po_page", po_id=po_id))
    except ValidationException as exc:
        flash(exc.message, "danger")
        return redirect(url_for("po.review_po_page", po_id=po_id))


def _reextract_po_from_storage(po: PurchaseOrder) -> tuple[PurchaseOrder, str | None]:
    """Download stored PDF, re-parse header/line items, and persist onto an editable PO."""
    if not po.original_pdf_storage_path:
        raise PDFUploadError("No original PDF is attached to this purchase order.")

    pdf_bytes = _storage_service().download_pdf_bytes(po.original_pdf_storage_path)
    extracted = parse_po_pdf(
        pdf_bytes,
        max_bytes=current_app.config["MAX_CONTENT_LENGTH"],
    )
    if not extracted.is_readable:
        return po, extracted.notice or "PDF text layer is unreadable."

    try:
        po.po_number = extracted.po_number
        po.po_date = extracted.po_date
        po.vendor_name = extracted.vendor_name
        po.document_total_paise = extracted.document_total_paise
        po.extraction_method = extracted.extraction_method
        po.updated_at = utc_now()
        db.session.execute(delete(POLineItem).where(POLineItem.po_id == po.id))
        for idx, item in enumerate(extracted.line_items, start=1):
            db.session.add(
                POLineItem(
                    po_id=po.id,
                    position=idx,
                    sku=item.sku,
                    description=item.description or "",
                    quantity=item.quantity if item.quantity is not None else Decimal("0"),
                    unit_price_paise=item.unit_price_paise if item.unit_price_paise is not None else 0,
                    line_total_paise=item.line_total_paise if item.line_total_paise is not None else 0,
                )
            )
        db.session.commit()
        db.session.expire_all()
    except IntegrityError as exc:
        db.session.rollback()
        raise DuplicatePOError(extracted.po_number or (po.po_number or "")) from exc

    return po, None


@po_bp.post("/pos/<int:po_id>/reextract")
@login_required_page
def reextract_po_page(po_id: int):
    """Re-parse the stored original PDF to refresh extracted header & line items."""
    po = get_authorized_po_for_creator_mutation(g.current_user, po_id)
    try:
        _po, notice = _reextract_po_from_storage(po)
        if notice:
            flash(notice, "warning")
        else:
            flash("Re-extracted header and line items from the original PDF.", "success")
    except (PDFUploadError, StorageError, DuplicatePOError) as exc:
        flash(str(exc), "danger")
    return redirect(url_for("po.review_po_page", po_id=po_id))


@po_bp.get("/pos/<int:po_id>")
@login_required_page
def detail_po_page(po_id: int):
    if should_serve_react_spa():
        return render_react_spa()
    po = get_authorized_po_for_view(g.current_user, po_id)
    report = evaluate_po_validation(po)
    return render_template(
        "po_detail.html",
        user=g.current_user,
        po=po,
        report=report,
        po_data=serialize_po(po, g.current_user),
    )


@po_bp.get("/pos/<int:po_id>/pdf")
@login_required_page
def view_po_pdf_page(po_id: int):
    po = get_authorized_po_for_view(g.current_user, po_id)
    if not po.original_pdf_storage_path:
        raise AuthorizationError("No PDF file is attached to this purchase order.", 404)

    storage = _storage_service()
    if request.args.get("signed") == "1" and storage.backend == "supabase":
        signed_url = storage.create_signed_url(po.original_pdf_storage_path)
        return redirect(signed_url)

    pdf_bytes = storage.download_pdf_bytes(po.original_pdf_storage_path)
    filename = (po.original_filename or f"po-{po.id}.pdf").replace('"', "")
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


# -------------------- JSON API Endpoints --------------------


@po_bp.get("/api/pos")
@login_required_api
def api_list_pos():
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "ALL").strip().upper()
    data = _query_dashboard_pos(g.current_user, q, status_filter)
    return (
        jsonify(
            {
                "my_pos": [serialize_po(po, g.current_user) for po in data["my_pos"]],
                "approval_queue": [serialize_po(po, g.current_user) for po in data["queue_pos"]],
                "decided_pos": [serialize_po(po, g.current_user) for po in data["decided_pos"]],
                "status_counts": data["status_counts"],
            }
        ),
        200,
    )


@po_bp.post("/api/pos/upload")
@login_required_api
def api_upload_po():
    try:
        file_storage = request.files.get("file")
        po, notice = _create_po_from_upload(g.current_user, file_storage)
        payload = serialize_po(po, g.current_user)
        if notice:
            payload["notice"] = notice
        return jsonify(payload), 201
    except PDFUploadError as exc:
        return jsonify({"error": str(exc)}), 400
    except DuplicatePOError as exc:
        return jsonify({"error": str(exc)}), 409
    except StorageError as exc:
        return jsonify({"error": str(exc)}), 502


@po_bp.post("/api/pos")
@login_required_api
def api_create_manual_po():
    require_creator_role(g.current_user)
    data = request.get_json(silent=True) or {}
    norm_num = normalize_po_number(data.get("po_number"))
    parsed_date = parse_date_to_iso(data.get("po_date"))
    norm_vendor = normalize_vendor_name(data.get("vendor_name"))
    total_paise = (
        data.get("document_total_paise")
        if isinstance(data.get("document_total_paise"), int)
        else parse_money_to_paise(data.get("document_total"))
    )
    raw_lines = data.get("line_items") or []

    now = utc_now()
    po = PurchaseOrder(
        po_number=norm_num,
        po_date=parsed_date,
        vendor_name=norm_vendor,
        document_total_paise=total_paise,
        status="DRAFT",
        creator_id=g.current_user.id,
        original_pdf_storage_path=None,
        original_filename=None,
        extraction_method="manual",
        created_at=now,
        updated_at=now,
    )
    try:
        db.session.add(po)
        db.session.flush()
        for idx, item in enumerate(raw_lines, start=1):
            qty = parse_quantity(item.get("quantity")) or Decimal("0")
            unit_p = (
                item.get("unit_price_paise")
                if isinstance(item.get("unit_price_paise"), int)
                else (parse_money_to_paise(item.get("unit_price")) or 0)
            )
            line_p = (
                item.get("line_total_paise")
                if isinstance(item.get("line_total_paise"), int)
                else (parse_money_to_paise(item.get("line_total")) or 0)
            )
            db.session.add(
                POLineItem(
                    po_id=po.id,
                    position=idx,
                    sku=(item.get("sku") or "").strip() or None,
                    description=(item.get("description") or "").strip(),
                    quantity=qty,
                    unit_price_paise=unit_p,
                    line_total_paise=line_p,
                )
            )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": f"PO number '{norm_num}' already exists in the system."}), 409

    created = get_authorized_po_for_view(g.current_user, po.id)
    return jsonify(serialize_po(created, g.current_user)), 201


@po_bp.get("/api/pos/<int:po_id>")
@login_required_api
def api_get_po(po_id: int):
    po = get_authorized_po_for_view(g.current_user, po_id)
    return jsonify(serialize_po(po, g.current_user)), 200


@po_bp.patch("/api/pos/<int:po_id>")
@login_required_api
def api_update_po(po_id: int):
    data = request.get_json(silent=True) or {}
    # Never allow mass assignment of creator_id, status, id, etc.
    raw_lines = data.get("line_items") if isinstance(data.get("line_items"), list) else []
    doc_total = (
        data.get("document_total_paise")
        if isinstance(data.get("document_total_paise"), int)
        else data.get("document_total")
    )
    try:
        po, _report = update_po_contents(
            g.current_user,
            po_id,
            po_number=data.get("po_number"),
            po_date=data.get("po_date"),
            vendor_name=data.get("vendor_name"),
            document_total=doc_total,
            raw_line_items=raw_lines,
        )
        return jsonify(serialize_po(po, g.current_user)), 200
    except DuplicatePOError as exc:
        return jsonify({"error": str(exc)}), 409


@po_bp.delete("/api/pos/<int:po_id>")
@login_required_api
def api_delete_po(po_id: int):
    """Soft-delete ONLY the owning creator's DRAFT PO; SUBMITTED/REJECTED/APPROVED are strictly blocked."""
    data = request.get_json(silent=True) or {}
    deleted = soft_delete_draft_po(g.current_user, po_id, reason=data.get("reason"))
    current_app.logger.info(
        "DRAFT PO soft-deleted: po_id=%s actor=%s", deleted.id, g.current_user.username
    )
    return (
        jsonify(
            {
                "id": deleted.id,
                "is_deleted": True,
                "message": "Draft purchase order archived/deleted safely.",
            }
        ),
        200,
    )


@po_bp.post("/api/pos/<int:po_id>/withdraw")
@login_required_api
def api_withdraw_po_blocked(po_id: int):
    """Explicitly reject withdrawal requests to comply with mandatory PEP approval integrity."""
    _ = get_authorized_po_for_view(g.current_user, po_id)
    return (
        jsonify(
            {
                "error": (
                    "Withdrawal or deletion of submitted purchase orders is disabled under "
                    "PEP Brands assignment workflow rules."
                )
            }
        ),
        409,
    )


@po_bp.post("/api/pos/<int:po_id>/submit")
@login_required_api
def api_submit_po(po_id: int):
    data = request.get_json(silent=True) or {}
    try:
        po = submit_po(g.current_user, po_id, remark=data.get("remark"))
        po = get_authorized_po_for_view(g.current_user, po.id)
        return jsonify(serialize_po(po, g.current_user)), 200
    except ValidationException as exc:
        return jsonify({"error": exc.message, "validation": exc.report.to_dict()}), 400
    except DuplicatePOError as exc:
        return jsonify({"error": str(exc)}), 409


@po_bp.post("/api/pos/<int:po_id>/reextract")
@login_required_api
def api_reextract_po(po_id: int):
    """Re-parse the stored original PDF for an editable DRAFT/REJECTED PO."""
    po = get_authorized_po_for_creator_mutation(g.current_user, po_id)
    try:
        _po, notice = _reextract_po_from_storage(po)
    except PDFUploadError as exc:
        return jsonify({"error": str(exc)}), 400
    except StorageError as exc:
        return jsonify({"error": str(exc)}), 502
    except DuplicatePOError as exc:
        return jsonify({"error": str(exc)}), 409

    refreshed = get_authorized_po_for_view(g.current_user, po.id)
    payload = serialize_po(refreshed, g.current_user)
    if notice:
        payload["notice"] = notice
    return jsonify(payload), 200


@po_bp.post("/api/pos/<int:po_id>/ocr")
@login_required_api
def api_run_nvidia_ocr(po_id: int):
    """Stage 2: Run consented NVIDIA Nemotron OCR extraction on an unreadable PO PDF."""
    po = get_authorized_po_for_creator_mutation(g.current_user, po_id)
    data = request.get_json(silent=True) or {}
    if data.get("consent") is not True:
        return (
            jsonify(
                {
                    "error": (
                        "Explicit user consent is required before sending document images to "
                        "the external NVIDIA OCR service."
                    )
                }
            ),
            400,
        )

    if not po.original_pdf_storage_path:
        return jsonify({"error": "No original PDF is attached to this purchase order."}), 400

    try:
        pdf_bytes = _storage_service().download_pdf_bytes(po.original_pdf_storage_path)
        extracted = extract_po_with_nvidia_ocr(
            pdf_bytes,
            max_bytes=current_app.config["MAX_CONTENT_LENGTH"],
            api_key=str(current_app.config.get("NVIDIA_API_KEY") or ""),
            enabled=bool(current_app.config.get("NVIDIA_OCR_ENABLED", False)),
            timeout_seconds=float(
                current_app.config.get(
                    "NVIDIA_OCR_TIMEOUT_SECONDS", DEFAULT_OCR_TIMEOUT_SECONDS
                )
            ),
            llm_enabled=bool(current_app.config.get("NVIDIA_LLM_ENABLED", True)),
            llm_model=str(
                current_app.config.get("NVIDIA_LLM_MODEL") or DEFAULT_NVIDIA_TEXT_LLM_MODEL
            ),
            cached_ocr_text=po.ocr_cached_text,
            cached_ocr_words_json=po.ocr_cached_words_json,
            force_rescan=bool(data.get("force_rescan", False)),
        )
    except PDFUploadError as exc:
        return jsonify({"error": str(exc)}), 400
    except StorageError as exc:
        return jsonify({"error": str(exc)}), 502

    if extracted.extraction_method == "text_layer":
        return (
            jsonify(
                {
                    "error": (
                        "This PDF already has a readable digital text layer; external NVIDIA "
                        "OCR is only used when PyMuPDF extraction fails."
                    )
                }
            ),
            400,
        )

    # Persist extracted raw OCR layout securely so retries do not repeat external image OCR
    if extracted.cached_ocr_text and not extracted.used_cached_ocr:
        po.ocr_cached_text = extracted.cached_ocr_text
        po.ocr_cached_words_json = extracted.cached_ocr_words_json

    if not extracted.is_readable:
        if extracted.cached_ocr_text and not extracted.used_cached_ocr:
            po.updated_at = utc_now()
            db.session.commit()
        refreshed = get_authorized_po_for_view(g.current_user, po.id)
        payload = serialize_po(refreshed, g.current_user)
        payload["ocr_succeeded"] = False
        payload["fallback_to_manual"] = True
        payload["used_cached_ocr"] = extracted.used_cached_ocr
        payload["llm_invoked"] = extracted.llm_invoked
        if extracted.notice:
            payload["notice"] = extracted.notice
        return jsonify(payload), 200

    if extracted.po_number:
        duplicate_id = db.session.execute(
            select(PurchaseOrder.id).where(
                PurchaseOrder.po_number == extracted.po_number,
                PurchaseOrder.id != po.id,
            )
        ).scalar_one_or_none()
        if duplicate_id is not None:
            if extracted.cached_ocr_text and not extracted.used_cached_ocr:
                po.updated_at = utc_now()
                db.session.commit()
            return (
                jsonify(
                    {
                        "error": (
                            f"PO number '{extracted.po_number}' already exists in the system."
                        )
                    }
                ),
                409,
            )

    try:
        po.po_number = extracted.po_number
        po.po_date = extracted.po_date
        po.vendor_name = extracted.vendor_name
        po.document_total_paise = extracted.document_total_paise
        po.extraction_method = extracted.extraction_method
        po.updated_at = utc_now()
        db.session.execute(delete(POLineItem).where(POLineItem.po_id == po.id))
        for idx, item in enumerate(extracted.line_items, start=1):
            db.session.add(
                POLineItem(
                    po_id=po.id,
                    position=idx,
                    sku=item.sku,
                    description=item.description or "",
                    quantity=item.quantity if item.quantity is not None else Decimal("0"),
                    unit_price_paise=(
                        item.unit_price_paise if item.unit_price_paise is not None else 0
                    ),
                    line_total_paise=(
                        item.line_total_paise if item.line_total_paise is not None else 0
                    ),
                )
            )
        db.session.commit()
        db.session.expire_all()
    except IntegrityError:
        db.session.rollback()
        dup_num = extracted.po_number or po.po_number or ""
        return (
            jsonify({"error": f"PO number '{dup_num}' already exists in the system."}),
            409,
        )

    refreshed = get_authorized_po_for_view(g.current_user, po.id)
    payload = serialize_po(refreshed, g.current_user)
    payload["ocr_succeeded"] = True
    payload["fallback_to_manual"] = False
    payload["used_cached_ocr"] = extracted.used_cached_ocr
    payload["llm_invoked"] = extracted.llm_invoked
    if extracted.ocr_json is not None:
        payload["ocr_json"] = extracted.ocr_json
    if extracted.notice:
        payload["notice"] = extracted.notice
    return jsonify(payload), 200


@po_bp.get("/api/pos/<int:po_id>/pdf")
@login_required_api
def api_get_po_pdf(po_id: int):
    po = get_authorized_po_for_view(g.current_user, po_id)
    if not po.original_pdf_storage_path:
        return jsonify({"error": "No PDF file is attached to this purchase order."}), 404

    storage = _storage_service()
    if request.args.get("mode") == "url" and storage.backend == "supabase":
        signed_url = storage.create_signed_url(po.original_pdf_storage_path)
        return jsonify({"signed_url": signed_url, "expires_in": storage.signed_ttl}), 200

    pdf_bytes = storage.download_pdf_bytes(po.original_pdf_storage_path)
    filename = (po.original_filename or f"po-{po.id}.pdf").replace('"', "")
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )
