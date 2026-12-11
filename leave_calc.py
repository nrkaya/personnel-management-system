"""Leave calculations: working days, public holidays and annual leave entitlement.

Annual leave follows Turkish Labour Law No. 4857:
  * Article 53: at least 14 days for 1 to 5 years of service (5 included),
    20 days for more than 5 and less than 15 years, 26 days from 15 years on.
    Employees aged 18 or younger, or 50 or older, get at least 20 days.
  * Article 56: weekly rest days and public holidays inside a leave are not
    counted as leave. This system uses a five-day week (Saturday and Sunday off).

The balance is shown per leave year, which starts on the employee's work
anniversary. Leave carried over from earlier years is not tracked.
"""
from datetime import date, timedelta
from decimal import Decimal

from flask import g, has_app_context

ANNUAL_LEAVE_TYPE = 'Yıllık İzin'
WEEKEND_DAYS = {5, 6}  # Saturday, Sunday
HALF = Decimal('0.5')


def _holiday_map():
    """All holidays as {date: half_day}, loaded once per request."""
    from models import ResmiTatil

    if not has_app_context():
        return {}
    cached = g.get('_resmi_tatiller')
    if cached is None:
        cached = {t.tarih: t.yarim_gun for t in ResmiTatil.query.all()}
        g._resmi_tatiller = cached
    return cached


def forget_cached_holidays():
    """Drop the per-request cache after holidays are added or removed."""
    if has_app_context():
        g.pop('_resmi_tatiller', None)


def working_days(start, end, holidays=None):
    """Working days from ``start`` to ``end``, both included.

    Weekends and full-day holidays count as zero, a half-day holiday on a
    weekday as half a day. Returns a Decimal such as 4 or 4.5.
    """
    if start is None or end is None or end < start:
        return Decimal('0')
    if holidays is None:
        holidays = _holiday_map()
    total = Decimal('0')
    day = start
    while day <= end:
        if day.weekday() not in WEEKEND_DAYS:
            if day not in holidays:
                total += 1
            elif holidays[day]:
                total += HALF
        day += timedelta(days=1)
    return total


def holidays_in_range(start, end):
    """Holidays on weekdays inside the range, for showing why days were left out."""
    from models import ResmiTatil

    if start is None or end is None or end < start:
        return []
    return [
        t for t in ResmiTatil.query.filter(
            ResmiTatil.tarih >= start, ResmiTatil.tarih <= end
        ).order_by(ResmiTatil.tarih).all()
        if t.tarih.weekday() not in WEEKEND_DAYS
    ]


def _anniversary(start, year):
    """The work anniversary in ``year``; 29 February falls back to 28 February."""
    try:
        return start.replace(year=year)
    except ValueError:
        return date(year, 2, 28)


def _age_on(birth, day):
    if birth is None:
        return None
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))


def entitlement_days(years_of_service, age=None):
    """Annual leave days for completed years of service (Article 53)."""
    if years_of_service < 1:
        return 0
    if years_of_service <= 5:
        days = 14
    elif years_of_service < 15:
        days = 20
    else:
        days = 26
    if age is not None and (age <= 18 or age >= 50):
        days = max(days, 20)
    return days


def leave_year(personel, on_day):
    """The leave year that contains ``on_day``: (start, end, years of service).

    Returns None when the start date is unknown or the employee has not yet
    completed a year of service on ``on_day``.
    """
    hired = personel.ise_giris_tarihi
    if hired is None or on_day is None:
        return None
    anniversary = _anniversary(hired, on_day.year)
    if anniversary > on_day:
        anniversary = _anniversary(hired, on_day.year - 1)
    years = anniversary.year - hired.year
    if years < 1:
        return None
    next_anniversary = _anniversary(hired, anniversary.year + 1)
    return anniversary, next_anniversary - timedelta(days=1), years


def annual_balance(personel, on_day=None, exclude_id=None):
    """Annual leave balance for the leave year that contains ``on_day``.

    ``exclude_id`` leaves one request out of the totals, so a request can be
    checked against the balance without counting itself.
    """
    from models import Izin

    on_day = on_day or date.today()
    info = {
        'hak': 0, 'kullanilan': Decimal('0'), 'bekleyen': Decimal('0'),
        'kalan': Decimal('0'), 'baslangic': None, 'bitis': None,
        'kidem': 0, 'durum': 'ok',
    }
    if personel.ise_giris_tarihi is None:
        info['durum'] = 'ise_giris_yok'
        return info
    period = leave_year(personel, on_day)
    if period is None:
        info['durum'] = 'bir_yil_dolmadi'
        info['hak_tarihi'] = _anniversary(personel.ise_giris_tarihi, personel.ise_giris_tarihi.year + 1)
        return info

    start, end, years = period
    info.update(baslangic=start, bitis=end, kidem=years,
                hak=entitlement_days(years, _age_on(personel.dogum_tarihi, start)))

    query = Izin.query.filter(
        Izin.personel_id == personel.id,
        Izin.tur == ANNUAL_LEAVE_TYPE,
        Izin.durum.in_(['Onaylandı', 'Beklemede']),
        Izin.baslangic >= start,
        Izin.baslangic <= end,
    )
    if exclude_id is not None:
        query = query.filter(Izin.id != exclude_id)
    for izin in query.all():
        days = izin.is_gunu
        if izin.durum == 'Onaylandı':
            info['kullanilan'] += days
        else:
            info['bekleyen'] += days
    info['kalan'] = Decimal(info['hak']) - info['kullanilan']
    return info


def format_days(value):
    """4 -> '4', 4.5 -> '4,5' in Turkish and '4.5' in English."""
    from i18n import get_locale

    value = Decimal(value)
    if value == value.to_integral_value():
        return str(int(value))
    text = format(value.normalize(), 'f')
    return text.replace('.', ',') if get_locale() == 'tr' else text


def register(app):
    app.add_template_filter(format_days, 'gun')
