"""Boş bir demo veritabanını örnek verilerle doldurur.

Render'ın ücretsiz planı gibi kalıcı diski olmayan ortamlarda SQLite her
yayında ve yeniden başlatmada sıfırlanır. Bu modül açılışta çalışır; veritabanı
boşsa bir yönetici hesabı, örnek personel ve izin kayıtları oluşturur.

Ortam değişkenleri:
    DEMO_SEED                 "0" ise hiç çalışmaz, "1" ise SQLite dışında da
                              çalışır. Tanımlı değilse yalnızca SQLite'ta çalışır.
    DEMO_ADMIN_USERNAME       Yönetici kullanıcı adı (varsayılan: admin).
    DEMO_ADMIN_PASSWORD       Yönetici parolası. Tanımlı değilse rastgele bir
                              parola üretilir ve yalnızca sunucu loguna yazılır.

Parola koda gömülmez; site herkese açık olduğu için bilinen bir parola
kullanılmamalıdır.
"""

import os
import random
import secrets
import string
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from database import db
from leave_calc import leave_year, working_days
from models import Izin, Kullanici, Log, Personel, utcnow
from utils import validate_password

DEMO_LEAVE_TYPES = ['Yıllık İzin', 'Yıllık İzin', 'Yıllık İzin', 'Mazeret İzni', 'Hastalık Raporu', 'Ücretsiz İzin']


def demo_seed_enabled(app):
    """DEMO_SEED ayarına ve veritabanı türüne göre çalışıp çalışmayacağını söyler."""
    flag = (os.environ.get('DEMO_SEED') or '').strip().lower()
    if flag in ('0', 'false', 'no', 'off'):
        return False
    if flag in ('1', 'true', 'yes', 'on'):
        return True
    return app.config['SQLALCHEMY_DATABASE_URI'].startswith('sqlite')


def generate_demo_password():
    """Parola kuralını (12+ karakter, büyük/küçük harf, rakam, özel karakter) sağlar."""
    rng = secrets.SystemRandom()
    chars = [
        rng.choice(string.ascii_uppercase),
        rng.choice(string.ascii_lowercase),
        rng.choice(string.digits),
        rng.choice('!@#$%*-_'),
    ]
    alphabet = string.ascii_letters + string.digits
    chars += [rng.choice(alphabet) for _ in range(12)]
    rng.shuffle(chars)
    return ''.join(chars)


def _weekday_on_or_after(day):
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def _demo_leave_type(personel, start, rng):
    """Annual leave only for staff who have already earned it."""
    tur = rng.choice(DEMO_LEAVE_TYPES)
    if tur == 'Yıllık İzin' and leave_year(personel, start) is None:
        return 'Mazeret İzni'
    return tur


def _demo_leaves(personeller, admin_username, rng, count=40):
    today = date.today()
    leaves = []
    for personel in rng.sample(personeller, min(count, len(personeller))):
        start = _weekday_on_or_after(today + timedelta(days=rng.randint(-60, 45)))
        end = _weekday_on_or_after(start + timedelta(days=rng.randint(0, 6)))
        if working_days(start, end) == 0:
            continue
        if start > today:
            durum = rng.choice(['Beklemede', 'Beklemede', 'Onaylandı', 'Reddedildi'])
        else:
            durum = rng.choice(['Onaylandı', 'Onaylandı', 'Onaylandı', 'Reddedildi'])
        karar = durum != 'Beklemede'
        leaves.append(Izin(
            personel_id=personel.id,
            baslangic=start,
            bitis=end,
            tur=_demo_leave_type(personel, start, rng),
            durum=durum,
            kullanici_adi=admin_username,
            onaylayan_kullanici_adi=admin_username if karar else None,
            karar_tarihi=utcnow() if karar else None,
        ))
    return leaves


def seed_demo(app, echo=print):
    """Veritabanında hiç kullanıcı yoksa demo verilerini yükler.

    Yüklediyse True, gerek görmediyse False döner.
    """
    if not demo_seed_enabled(app):
        echo('Demo verisi: DEMO_SEED ayarı nedeniyle atlandı.')
        return False
    if Kullanici.query.first() is not None:
        echo('Demo verisi: veritabanında kullanıcı var, atlandı.')
        return False

    username = (os.environ.get('DEMO_ADMIN_USERNAME') or 'admin').strip() or 'admin'
    password = os.environ.get('DEMO_ADMIN_PASSWORD') or ''
    generated = False
    if not validate_password(password)[0]:
        if password:
            echo('Demo verisi: DEMO_ADMIN_PASSWORD parola kuralına uymuyor, rastgele parola üretildi.')
        password = generate_demo_password()
        generated = True

    db.session.add(Kullanici(
        kullanici_adi=username,
        ad_soyad='Demo Yönetici',
        sifre_hash=generate_password_hash(password),
        rol='Admin',
        aktif_mi=True,
    ))

    from seed_realistic import build_personnel

    personeller = build_personnel()
    if not Personel.query.first():
        db.session.add_all(personeller)
        db.session.flush()
        leaves = _demo_leaves(personeller, username, random.Random())
        db.session.add_all(leaves)
    else:
        personeller, leaves = [], []

    db.session.add(Log(
        kullanici_adi='Sistem',
        islem_tipi='Demo Verisi',
        detay=f'Demo yöneticisi ({username}), {len(personeller)} personel ve {len(leaves)} izin kaydı oluşturuldu.',
        tarih_saat=utcnow(),
    ))
    db.session.commit()

    echo(f'Demo verisi: {len(personeller)} personel ve {len(leaves)} izin kaydı yüklendi.')
    if generated:
        echo(f'Demo verisi: yönetici "{username}", parola: {password}')
        echo('Demo verisi: kalıcı bir parola için DEMO_ADMIN_PASSWORD ortam değişkenini tanımlayın.')
    else:
        echo(f'Demo verisi: yönetici "{username}", parola DEMO_ADMIN_PASSWORD ile tanımlı.')
    return True
