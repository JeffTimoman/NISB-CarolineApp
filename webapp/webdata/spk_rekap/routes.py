"""Routes for Rekap SPK Bulanan and App Settings."""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from webdata import db
from webdata.models import (
    DEFAULT_APP_SETTINGS,
    AppSetting,
    SpkRekapBatch,
    ensure_default_settings,
    get_app_settings_dict,
)
from webdata.utils.spk_rekap_generator import (
    build_spk_filename,
    generate_spk_docx_bytes,
    generate_spk_pdf_bytes,
)
from webdata.utils.spk_rekap_parser import (
    INDONESIAN_MONTHS,
    group_spk_items,
    parse_multiple_memos,
)

spk_rekap = Blueprint("spk_rekap", __name__)


@spk_rekap.route("/upload", methods=["POST"])
def upload_memos():
    files = request.files.getlist("excel_files")
    valid_files = [f for f in files if f and f.filename and f.filename.lower().endswith((".xlsx", ".xlsm"))]
    if not valid_files:
        return jsonify({"error": "Pilih minimal 1 file Excel (.xlsx) memo."}), 400

    file_entries = []
    for f in valid_files:
        raw = f.read()
        file_entries.append((io.BytesIO(raw), f.filename))

    try:
        parsed = parse_multiple_memos(file_entries)
    except Exception as exc:
        return jsonify({"error": f"Gagal membaca file Excel: {exc}"}), 400

    now = datetime.now()
    letter_month = (request.form.get("letter_month") or "").strip() or INDONESIAN_MONTHS[now.month - 1]
    letter_year_raw = (request.form.get("letter_year") or "").strip()
    try:
        letter_year = int(letter_year_raw) if letter_year_raw else now.year
    except ValueError:
        letter_year = now.year

    report_period = (request.form.get("report_period") or "").strip() or parsed["report_period"]
    batch_name = f"Rekap SPK {report_period} ({now.strftime('%d/%m/%Y %H:%M')})"

    batch = SpkRekapBatch(
        name=batch_name,
        report_period=report_period,
        letter_month=letter_month,
        letter_year=letter_year,
        source_files_json=json.dumps(parsed["files"], ensure_ascii=False),
        items_json=json.dumps(parsed["items"], ensure_ascii=False),
    )
    db.session.add(batch)
    db.session.commit()

    groups = group_spk_items(parsed["items"])
    return jsonify({
        "success": True,
        "id": batch.id,
        "file_count": len(parsed["files"]),
        "total_items": len(parsed["items"]),
        "group_count": len(groups),
        "report_period": report_period,
        "detail_url": url_for("spk_rekap.detail", batch_id=batch.id),
    })


@spk_rekap.route("/detail/<batch_id>", methods=["GET"])
def detail(batch_id):
    batch = SpkRekapBatch.query.get_or_404(batch_id)
    source_files = json.loads(batch.source_files_json or "[]")
    items = json.loads(batch.items_json or "[]")
    groups = group_spk_items(items)
    settings = get_app_settings_dict()

    return render_template(
        "spk_rekap/detail.html",
        batch=batch,
        source_files=source_files,
        groups=groups,
        total_items=len(items),
        settings=settings,
        months=INDONESIAN_MONTHS,
    )


@spk_rekap.route("/detail/<batch_id>/metadata", methods=["POST"])
def update_metadata(batch_id):
    batch = SpkRekapBatch.query.get_or_404(batch_id)
    name = (request.form.get("name") or "").strip()
    report_period = (request.form.get("report_period") or "").strip()
    letter_month = (request.form.get("letter_month") or "").strip()
    letter_year_raw = (request.form.get("letter_year") or "").strip()

    if name:
        batch.name = name
    if report_period:
        batch.report_period = report_period
    if letter_month:
        batch.letter_month = letter_month
    if letter_year_raw:
        try:
            batch.letter_year = int(letter_year_raw)
        except ValueError:
            pass

    db.session.commit()
    flash("Metadata surat SPK berhasil diperbarui.", "success")
    return redirect(url_for("spk_rekap.detail", batch_id=batch.id))


@spk_rekap.route("/download/<batch_id>/<fmt>", methods=["GET"])
def download_spk(batch_id, fmt):
    fmt = fmt.lower()
    if fmt not in ("docx", "pdf"):
        abort(400)

    batch = SpkRekapBatch.query.get_or_404(batch_id)
    items = json.loads(batch.items_json or "[]")
    groups = group_spk_items(items)
    settings = get_app_settings_dict()

    category = (request.args.get("category") or "").strip()
    vendor = (request.args.get("vendor") or "").strip()

    if category and vendor:
        matched = next(
            (g for g in groups if g["category"].lower() == category.lower() and g["vendor"].lower() == vendor.lower()),
            None,
        )
        if not matched:
            abort(404)
        gen_fn = generate_spk_docx_bytes if fmt == "docx" else generate_spk_pdf_bytes
        content = gen_fn(
            category=matched["category"],
            vendor=matched["vendor"],
            items=matched["items"],
            report_period=batch.report_period,
            letter_month=batch.letter_month,
            letter_year=batch.letter_year,
            settings=settings,
        )
        filename = build_spk_filename(
            matched["category"], matched["vendor"], matched["items"], batch.report_period, fmt
        )
        mimetype = (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if fmt == "docx"
            else "application/pdf"
        )
        return send_file(io.BytesIO(content), as_attachment=True, download_name=filename, mimetype=mimetype)

    # Otherwise download all groups as a ZIP archive
    if not groups:
        abort(404)
    zip_buf = io.BytesIO()
    gen_fn = generate_spk_docx_bytes if fmt == "docx" else generate_spk_pdf_bytes
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for g in groups:
            content = gen_fn(
                category=g["category"],
                vendor=g["vendor"],
                items=g["items"],
                report_period=batch.report_period,
                letter_month=batch.letter_month,
                letter_year=batch.letter_year,
                settings=settings,
            )
            filename = build_spk_filename(g["category"], g["vendor"], g["items"], batch.report_period, fmt)
            zf.writestr(filename, content)
    zip_buf.seek(0)
    zip_name = f"Rekap_SPK_{batch.report_period.replace(' ', '_')}_{fmt.upper()}.zip"
    return send_file(zip_buf, as_attachment=True, download_name=zip_name, mimetype="application/zip")


@spk_rekap.route("/settings", methods=["GET", "POST"])
def settings_page():
    ensure_default_settings()
    if request.method == "POST":
        for key, _, _, _ in DEFAULT_APP_SETTINGS:
            if key in request.form:
                row = AppSetting.query.get(key)
                if row:
                    row.value = request.form.get(key, "").strip()
        db.session.commit()
        flash("Pengaturan SPK berhasil disimpan.", "success")
        next_url = request.form.get("next") or request.args.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect(url_for("spk_rekap.settings_page"))

    settings_map = {row.key: row for row in AppSetting.query.all()}
    ordered_settings = [settings_map[k] for k, _, _, _ in DEFAULT_APP_SETTINGS if k in settings_map]
    now = datetime.now()
    return render_template(
        "spk_rekap/settings.html",
        settings_list=ordered_settings,
        settings_dict={s.key: s.value for s in ordered_settings},
        current_month=INDONESIAN_MONTHS[now.month - 1],
        current_year=now.year,
        next_url=request.args.get("next", ""),
    )


@spk_rekap.route("/api/batches", methods=["GET"])
def api_batches():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 5, type=int)
    pagination = SpkRekapBatch.query.order_by(SpkRekapBatch.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    items = []
    for b in pagination.items:
        parsed_items = json.loads(b.items_json or "[]")
        files = json.loads(b.source_files_json or "[]")
        groups = group_spk_items(parsed_items)
        items.append({
            "id": b.id,
            "name": b.name,
            "report_period": b.report_period,
            "letter_month": b.letter_month,
            "letter_year": b.letter_year,
            "file_count": len(files),
            "files": [f.get("filename", "") for f in files],
            "item_count": len(parsed_items),
            "group_count": len(groups),
            "groups": [
                {
                    "category": g["category"],
                    "vendor": g["vendor"],
                    "count": g["count"],
                    "docx_url": url_for("spk_rekap.download_spk", batch_id=b.id, fmt="docx", category=g["category"], vendor=g["vendor"]),
                    "pdf_url": url_for("spk_rekap.download_spk", batch_id=b.id, fmt="pdf", category=g["category"], vendor=g["vendor"]),
                }
                for g in groups
            ],
            "created_at": b.created_at.strftime("%d %b %Y %H:%M") if b.created_at else "",
            "detail_url": url_for("spk_rekap.detail", batch_id=b.id),
            "docx_zip_url": url_for("spk_rekap.download_spk", batch_id=b.id, fmt="docx"),
            "pdf_zip_url": url_for("spk_rekap.download_spk", batch_id=b.id, fmt="pdf"),
            "delete_url": url_for("spk_rekap.delete_batch", batch_id=b.id),
        })
    return jsonify({
        "items": items,
        "page": pagination.page,
        "pages": pagination.pages,
        "has_next": pagination.has_next,
        "has_prev": pagination.has_prev,
        "next_num": pagination.next_num,
        "prev_num": pagination.prev_num,
        "total": pagination.total,
    })


@spk_rekap.route("/api/batches/<batch_id>/name", methods=["PUT"])
def rename_batch(batch_id):
    data = request.get_json(silent=True) or {}
    new_name = (data.get("name") or "").strip()
    if not new_name:
        return jsonify({"error": "Nama tidak boleh kosong"}), 400
    batch = SpkRekapBatch.query.get_or_404(batch_id)
    batch.name = new_name
    db.session.commit()
    return jsonify({"success": True, "name": batch.name})


@spk_rekap.route("/delete/<batch_id>", methods=["POST"])
def delete_batch(batch_id):
    batch = SpkRekapBatch.query.get_or_404(batch_id)
    db.session.delete(batch)
    db.session.commit()
    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
        return jsonify({"success": True})
    flash("Rekap SPK berhasil dihapus.", "success")
    return redirect(url_for("main.history"))
