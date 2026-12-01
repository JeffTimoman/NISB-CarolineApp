from webdata import db
import uuid
from datetime import datetime


def default_name():
    return f"Summary Bandwith - {datetime.now().strftime('%d:%m:%y %H:%M')}"


def default_ipalloc_name():
    return f"IP Allocation - {datetime.now().strftime('%d:%m:%y %H:%M')}"


class SummaryBandwith(db.Model):
    __tablename__ = "summarybandwiths"
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()), unique=True, nullable=False)
    name = db.Column(db.String(100), default=default_name)
    pdf_filename = db.Column(db.String(100))
    pdf_original_name = db.Column(db.String(4000))
    csv_filename = db.Column(db.String(100))
    created_at = db.Column(db.DateTime, server_default=db.func.now())
    updated_at = db.Column(db.DateTime, server_default=db.func.now(), onupdate=db.func.now())


class IpAllocation(db.Model):
    __tablename__ = "ipallocations"
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()), unique=True, nullable=False)
    name = db.Column(db.String(200), default=default_ipalloc_name)
    start_ip = db.Column(db.String(50))
    provider = db.Column(db.String(100))
    details = db.relationship("IpAllocationDetail", backref="ipallocation", cascade="all, delete-orphan", lazy=True)

    original_excel_name = db.Column(db.String(4000))
    excel_filename = db.Column(db.String(100))

    created_at = db.Column(db.DateTime, server_default=db.func.now())
    updated_at = db.Column(db.DateTime, server_default=db.func.now(), onupdate=db.func.now())


class IpAllocationDetail(db.Model):
    __tablename__ = "ipallocationdetails"
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()), unique=True, nullable=False)
    ip_allocation_id = db.Column(db.String(36), db.ForeignKey("ipallocations.id", ondelete='CASCADE'))
    order = db.Column(db.Integer)

    # Given in excel
    location = db.Column(db.String(100))
    address = db.Column(db.String(200))
    lat = db.Column(db.String(50))
    long = db.Column(db.String(50))
    pic_bca = db.Column(db.String(100))
    pic_bca_phone = db.Column(db.String(50))
    online_date = db.Column(db.DateTime, nullable=True)

    # Default to be filled
    mask = db.Column(db.String(10), default="/29")
    bandwidth = db.Column(db.String(50), default="64 Kbps")
    quota = db.Column(db.String(50), default="1 Gb")

    start_ip = db.Column(db.String(50), default="-")
    end_ip = db.Column(db.String(50), default="-")

    created_at = db.Column(db.DateTime, server_default=db.func.now())
    updated_at = db.Column(db.DateTime, server_default=db.func.now(), onupdate=db.func.now())


DEFAULT_APP_SETTINGS = [
    ("spk_signer_name", "ALEXANDER ARYO NUGROHO", "Nama Penandatangan", "Nama pejabat penandatangan pada bagian bawah SPK"),
    ("spk_signer_title", "PJS Kabiro NIS B", "Jabatan Penandatangan", "Jabatan penandatangan di bawah nama"),
    ("spk_created_by", "By : OLN", "Dibuat Oleh (By)", "Teks inisial pembuat surat (contoh: By : OLN)"),
    ("spk_city", "Jakarta", "Kota Surat", "Kota pada tanggal surat (contoh: Jakarta)"),
    ("spk_letter_prefix", "/IIO/", "Format Nomor Surat", "Bagian tengah nomor surat sebelum tahun (contoh: /IIO/ -> No: /IIO/2026)"),
    ("spk_pic_lokasi", "Ibu Rara (0857-7536-9737)\nIbu Anggi (0813-7740-6627)", "PIC Lokasi", "Daftar PIC Lokasi (satu nama per baris)"),
    ("spk_bandwidth", "64 Kbps", "Bandwidth Default", "Bandwidth default untuk SPK Instalasi"),
    ("spk_kuota", "1 Gb", "Kuota Default", "Kuota default untuk SPK Instalasi"),
    ("spk_jenis_relokasi", "Outdoor", "Jenis Relokasi Default", "Jenis relokasi default untuk SPK Relokasi"),
    ("spk_telkomsel_company", "PT Telekomunikasi Selular", "Perusahaan Vendor Telkomsel", "Nama resmi perusahaan untuk vendor Telkomsel"),
    ("spk_telkomsel_up", "UP. Pak Satya", "UP Vendor Telkomsel", "Baris UP untuk surat ke Telkomsel"),
    ("spk_indosat_company", "PT Indosat", "Perusahaan Vendor Indosat", "Nama resmi perusahaan untuk vendor Indosat"),
    ("spk_indosat_up", "UP. Ibu Isabella", "UP Vendor Indosat", "Baris UP untuk surat ke Indosat"),
]


class AppSetting(db.Model):
    __tablename__ = "app_settings"
    key = db.Column(db.String(100), primary_key=True)
    value = db.Column(db.Text, nullable=False, default="")
    label = db.Column(db.String(200), nullable=False, default="")
    description = db.Column(db.String(500), nullable=True)
    updated_at = db.Column(db.DateTime, server_default=db.func.now(), onupdate=db.func.now())


class SpkRekapBatch(db.Model):
    __tablename__ = "spk_rekap_batches"
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()), unique=True, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    report_period = db.Column(db.String(100), nullable=False, default="")
    letter_month = db.Column(db.String(50), nullable=False, default="")
    letter_year = db.Column(db.Integer, nullable=False, default=lambda: datetime.now().year)
    source_files_json = db.Column(db.Text, nullable=False, default="[]")
    items_json = db.Column(db.Text, nullable=False, default="[]")
    created_at = db.Column(db.DateTime, server_default=db.func.now())
    updated_at = db.Column(db.DateTime, server_default=db.func.now(), onupdate=db.func.now())


def ensure_default_settings():
    """Ensure app_settings table has all default keys without overwriting existing values."""
    existing = {row.key for row in AppSetting.query.all()}
    added = False
    for key, value, label, description in DEFAULT_APP_SETTINGS:
        if key not in existing:
            db.session.add(AppSetting(key=key, value=value, label=label, description=description))
            added = True
    if added:
        db.session.commit()


def get_app_settings_dict():
    """Return all app_settings as a {key: value} dict, falling back to defaults."""
    ensure_default_settings()
    defaults = {k: v for k, v, _, _ in DEFAULT_APP_SETTINGS}
    rows = AppSetting.query.all()
    for row in rows:
        defaults[row.key] = row.value
    return defaults
