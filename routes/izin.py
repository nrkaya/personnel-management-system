from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, jsonify
from sqlalchemy.orm import selectinload
from database import db
from i18n import _
from leave_calc import ANNUAL_LEAVE_TYPE, annual_balance, format_days, holidays_in_range, working_days
from models import Izin, Personel
from utils import (
    can_access_personnel, get_active_session_user, log_action, permission_required,
    safe_redirect_target, scope_personnel, utcnow,
)

izin_bp = Blueprint('izin', __name__)

LEAVE_TYPES = {'Yıllık İzin', 'Mazeret İzni', 'Hastalık Raporu', 'Ücretsiz İzin', 'Doğum İzni', 'Evlilik İzni'}
LEAVE_STATUSES = {'Beklemede', 'Onaylandı', 'Reddedildi'}
# A pending request can only be approved or rejected; a decided one is locked.
DECISIONS = {'Onaylandı', 'Reddedildi'}
MAX_REASON_LENGTH = 1000
PER_PAGE = 30


def _parse_day(value):
    try:
        return datetime.strptime(value or '', '%Y-%m-%d').date()
    except ValueError:
        return None


def _balance_problem(personel, baslangic, days, exclude_id=None, count_pending=True):
    """Why an annual leave of ``days`` would not fit the balance, or None."""
    bakiye = annual_balance(personel, baslangic, exclude_id=exclude_id)
    if bakiye['durum'] == 'ise_giris_yok':
        return _('msg_leave_no_start_date')
    if bakiye['durum'] == 'bir_yil_dolmadi':
        return _('msg_leave_not_entitled', date=bakiye['hak_tarihi'].strftime('%d.%m.%Y'))
    available = bakiye['kalan'] - (bakiye['bekleyen'] if count_pending else 0)
    if days > available:
        return _('msg_leave_balance_exceeded', days=format_days(days), left=format_days(max(available, 0)))
    return None


def _get_visible_leave(id):
    izin = db.get_or_404(Izin, id)
    if izin.personel is None or not can_access_personnel(izin.personel):
        abort(404)
    return izin


@izin_bp.route('/izinler')
@permission_required('view')
def index():
    filter_tur = request.args.get('tur', '').strip()
    filter_durum = request.args.get('durum', '').strip()
    page = max(request.args.get('page', 1, type=int) or 1, 1)

    query = scope_personnel(
        Izin.query.join(Personel).options(selectinload(Izin.personel)).filter(Personel.aktif_mi.is_(True))
    )

    if filter_tur in LEAVE_TYPES:
        query = query.filter(Izin.tur == filter_tur)
    if filter_durum in LEAVE_STATUSES:
        query = query.filter(Izin.durum == filter_durum)

    pagination = query.order_by(Izin.baslangic.desc(), Izin.id.desc()).paginate(
        page=page, per_page=PER_PAGE, error_out=False
    )

    return render_template(
        'izinler.html',
        izinler=pagination.items,
        pagination=pagination,
        filter_tur=filter_tur,
        filter_durum=filter_durum,
    )

@izin_bp.route('/izin/ekle/<int:personel_id>', methods=['POST'])
@permission_required('leaves')
def ekle(personel_id):
    user = get_active_session_user()
    p = db.get_or_404(Personel, personel_id)
    if not p.aktif_mi or not can_access_personnel(p, user):
        abort(404)
    baslangic_str = request.form.get('baslangic')
    bitis_str = request.form.get('bitis')
    tur = request.form.get('tur', 'Yıllık İzin')
    aciklama = request.form.get('aciklama', '').strip()

    baslangic = _parse_day(baslangic_str)
    bitis = _parse_day(bitis_str)
    if baslangic is None or bitis is None:
        flash(_('msg_leave_invalid_dates'), 'error')
        return redirect(url_for('personel.profile', id=personel_id))

    if bitis < baslangic:
        flash(_('msg_leave_end_before_start'), 'error')
        return redirect(url_for('personel.profile', id=personel_id))

    if tur not in LEAVE_TYPES:
        flash(_('msg_leave_invalid_type'), 'error')
        return redirect(url_for('personel.profile', id=personel_id))

    if len(aciklama) > MAX_REASON_LENGTH:
        flash(_('msg_field_too_long', field=_('leaves_modal_reason'), max=MAX_REASON_LENGTH), 'error')
        return redirect(url_for('personel.profile', id=personel_id))

    overlaps = Izin.query.filter(
        Izin.personel_id == personel_id,
        Izin.durum.in_(['Beklemede', 'Onaylandı']),
        Izin.baslangic <= bitis,
        Izin.bitis >= baslangic,
    ).first()
    if overlaps:
        flash(_('msg_leave_overlap'), 'error')
        return redirect(url_for('personel.profile', id=personel_id))

    days = working_days(baslangic, bitis)
    if days == 0:
        flash(_('msg_leave_no_working_days'), 'error')
        return redirect(url_for('personel.profile', id=personel_id))

    if tur == ANNUAL_LEAVE_TYPE:
        problem = _balance_problem(p, baslangic, days)
        if problem:
            flash(problem, 'error')
            return redirect(url_for('personel.profile', id=personel_id))

    yeni_izin = Izin(
        personel_id=personel_id,
        baslangic=baslangic,
        bitis=bitis,
        tur=tur,
        durum='Beklemede',
        kullanici_adi=user.kullanici_adi,
        aciklama=aciklama or None
    )
    db.session.add(yeni_izin)
    db.session.commit()

    log_action(user.kullanici_adi, 'İzin Talebi Oluşturuldu', f"{p.tam_ad} için {baslangic} - {bitis} arası {format_days(days)} iş günü {tur} talebi oluşturuldu.")
    flash(_('msg_leave_created', name=p.tam_ad, type=_(tur), days=format_days(days)), 'success')
    return redirect(url_for('personel.profile', id=personel_id))

@izin_bp.route('/izin/durum/<int:id>', methods=['POST'])
@permission_required('leaves')
def durum_guncelle(id):
    user = get_active_session_user()
    izin = _get_visible_leave(id)
    yeni_durum = request.form.get('durum', '')
    back = safe_redirect_target(request.referrer) or url_for('izin.index')
    if yeni_durum not in DECISIONS:
        flash(_('msg_leave_invalid_status'), 'error')
        return redirect(back)
    if izin.karar_verildi:
        flash(_('msg_leave_locked'), 'error')
        return redirect(back)
    if yeni_durum == 'Onaylandı' and izin.tur == ANNUAL_LEAVE_TYPE:
        # Other pending requests do not block an approval; only approved leave does.
        problem = _balance_problem(izin.personel, izin.baslangic, izin.is_gunu,
                                   exclude_id=izin.id, count_pending=False)
        if problem:
            flash(problem, 'error')
            return redirect(back)
    eski_durum = izin.durum
    izin.durum = yeni_durum
    izin.onaylayan_kullanici_adi = user.kullanici_adi
    izin.karar_tarihi = utcnow()
    db.session.commit()

    log_action(user.kullanici_adi, 'İzin Durumu Güncellendi', f"İzin #{id} ({izin.personel.tam_ad}) durumu '{eski_durum}' -> '{yeni_durum}' yapıldı.")
    flash(_('msg_leave_status_updated', status=_(yeni_durum)), 'success')
    return redirect(back)

@izin_bp.route('/izin/hesapla/<int:personel_id>')
@permission_required('leaves')
def hesapla(personel_id):
    """Working days and the balance after the request, for the leave form."""
    p = db.get_or_404(Personel, personel_id)
    if not p.aktif_mi or not can_access_personnel(p):
        abort(404)
    baslangic = _parse_day(request.args.get('baslangic'))
    bitis = _parse_day(request.args.get('bitis'))
    tur = request.args.get('tur', ANNUAL_LEAVE_TYPE)
    if baslangic is None or bitis is None or bitis < baslangic or tur not in LEAVE_TYPES:
        return jsonify({'gecerli': False}), 400

    days = working_days(baslangic, bitis)
    result = {
        'gecerli': True,
        'is_gunu': format_days(days),
        'takvim_gunu': (bitis - baslangic).days + 1,
        'tatiller': [
            {'tarih': t.tarih.strftime('%d.%m.%Y'), 'ad': t.ad, 'yarim_gun': t.yarim_gun}
            for t in holidays_in_range(baslangic, bitis)
        ],
        'yillik': tur == ANNUAL_LEAVE_TYPE,
    }
    if tur == ANNUAL_LEAVE_TYPE:
        bakiye = annual_balance(p, baslangic)
        available = bakiye['kalan'] - bakiye['bekleyen']
        result.update(
            bakiye_durumu=bakiye['durum'],
            hak=bakiye['hak'],
            kalan_once=format_days(available),
            kalan_sonra=format_days(available - days),
            yetersiz=bakiye['durum'] != 'ok' or days > available,
            uyari=_balance_problem(p, baslangic, days),
        )
    return jsonify(result)

@izin_bp.route('/izin/sil/<int:id>', methods=['POST'])
@permission_required('leave_delete')
def sil(id):
    user = get_active_session_user()
    izin = _get_visible_leave(id)
    pid = izin.personel_id
    detail = f"{izin.personel.tam_ad} için {izin.baslangic} - {izin.bitis} arası {izin.tur} kaydı silindi (İzin #{id}, durum: {izin.durum})."
    db.session.delete(izin)
    db.session.commit()

    log_action(user.kullanici_adi, 'İzin Silindi', detail)
    flash(_('msg_leave_deleted'), 'success')
    return redirect(url_for('personel.profile', id=pid))
