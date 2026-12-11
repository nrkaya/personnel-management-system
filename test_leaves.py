"""Working days, public holidays, annual leave balance and the decision lock."""
import unittest
from datetime import date, timedelta
from decimal import Decimal

from werkzeug.security import generate_password_hash

from app import create_app
from database import db
from leave_calc import annual_balance, entitlement_days, leave_year, working_days
from models import Izin, Kullanici, Personel, ResmiTatil


class LeaveRulesTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.client = self.app.test_client()
        self.ctx = self.app.test_request_context()
        self.ctx.push()
        db.create_all()
        db.session.add_all([
            ResmiTatil(tarih=date(2027, 1, 1), ad='Yılbaşı', yarim_gun=False),
            ResmiTatil(tarih=date(2027, 10, 28), ad='Cumhuriyet Bayramı Arifesi', yarim_gun=True),
            ResmiTatil(tarih=date(2027, 10, 29), ad='Cumhuriyet Bayramı', yarim_gun=False),
        ])
        self.admin = Kullanici(kullanici_adi='admin', sifre_hash=generate_password_hash('Admin123!'),
                               rol='Admin', aktif_mi=True)
        db.session.add(self.admin)
        today = date.today()
        # Seven years of service: 20 days a year.
        self.veteran = Personel(ad='Ayşe', soyad='Kara', departman='IT',
                                ise_giris_tarihi=today.replace(year=today.year - 7) - timedelta(days=30),
                                dogum_tarihi=date(1990, 5, 5))
        self.newcomer = Personel(ad='Can', soyad='Ak', departman='IT',
                                 ise_giris_tarihi=today - timedelta(days=100))
        db.session.add_all([self.veteran, self.newcomer])
        db.session.commit()
        with self.client.session_transaction() as sess:
            sess['kullanici_adi'] = 'admin'
            sess['user_id'] = self.admin.id
            sess['oturum_surumu'] = self.admin.oturum_surumu

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    # --- calculations -----------------------------------------------------
    def test_weekend_is_not_counted(self):
        # Friday 8 January to Monday 11 January 2027.
        self.assertEqual(working_days(date(2027, 1, 8), date(2027, 1, 11)), 2)

    def test_public_holiday_is_not_counted(self):
        # Thursday 31 December 2026 to Monday 4 January 2027, 1 January is a holiday.
        self.assertEqual(working_days(date(2026, 12, 31), date(2027, 1, 4)), 2)

    def test_half_day_eve_counts_half(self):
        # Wednesday 27 to Friday 29 October 2027: full day, eve, holiday.
        self.assertEqual(working_days(date(2027, 10, 27), date(2027, 10, 29)), Decimal('1.5'))

    def test_entitlement_follows_article_53(self):
        self.assertEqual(entitlement_days(0), 0)
        self.assertEqual(entitlement_days(1), 14)
        self.assertEqual(entitlement_days(5), 14)
        self.assertEqual(entitlement_days(6), 20)
        self.assertEqual(entitlement_days(14), 20)
        self.assertEqual(entitlement_days(15), 26)
        self.assertEqual(entitlement_days(2, age=18), 20)
        self.assertEqual(entitlement_days(2, age=50), 20)
        self.assertEqual(entitlement_days(16, age=55), 26)

    def test_leave_year_starts_on_work_anniversary(self):
        p = Personel(ad='X', soyad='Y', ise_giris_tarihi=date(2020, 2, 29))
        start, end, years = leave_year(p, date(2026, 12, 11))
        self.assertEqual((start, end, years), (date(2026, 2, 28), date(2027, 2, 27), 6))
        self.assertIsNone(leave_year(Personel(ise_giris_tarihi=date(2026, 6, 1)), date(2026, 12, 11)))

    def test_balance_counts_approved_and_pending_separately(self):
        start = self._next_monday()
        db.session.add_all([
            Izin(personel_id=self.veteran.id, baslangic=start, bitis=start + timedelta(days=4),
                 tur='Yıllık İzin', durum='Onaylandı'),
            Izin(personel_id=self.veteran.id, baslangic=start + timedelta(days=7),
                 bitis=start + timedelta(days=8), tur='Yıllık İzin', durum='Beklemede'),
            Izin(personel_id=self.veteran.id, baslangic=start + timedelta(days=14),
                 bitis=start + timedelta(days=14), tur='Mazeret İzni', durum='Onaylandı'),
        ])
        db.session.commit()
        bakiye = annual_balance(self.veteran, start)
        self.assertEqual(bakiye['hak'], 20)
        self.assertEqual(bakiye['kullanilan'] + bakiye['bekleyen'], working_days(start, start + timedelta(days=4))
                         + working_days(start + timedelta(days=7), start + timedelta(days=8)))
        self.assertEqual(bakiye['kalan'], 20 - bakiye['kullanilan'])

    # --- requests -----------------------------------------------------------
    def _next_monday(self):
        day = date.today() + timedelta(days=7)
        return day - timedelta(days=day.weekday())

    def _request(self, personel, start, end, tur='Yıllık İzin'):
        return self.client.post(f'/izin/ekle/{personel.id}', data={
            'baslangic': start.isoformat(), 'bitis': end.isoformat(), 'tur': tur,
        })

    def test_request_within_balance_is_created(self):
        start = self._next_monday()
        self._request(self.veteran, start, start + timedelta(days=4))
        izin = Izin.query.filter_by(personel_id=self.veteran.id).one()
        self.assertEqual(izin.durum, 'Beklemede')
        self.assertEqual(izin.is_gunu, working_days(start, start + timedelta(days=4)))

    def test_request_over_balance_is_refused(self):
        start = self._next_monday()
        self._request(self.veteran, start, start + timedelta(days=40))
        self.assertEqual(Izin.query.count(), 0)

    def test_pending_requests_reserve_balance(self):
        start = self._next_monday()
        self._request(self.veteran, start, start + timedelta(days=11))           # about 10 days
        self._request(self.veteran, start + timedelta(days=14), start + timedelta(days=35))  # over the 10 days left
        self.assertEqual(Izin.query.count(), 1)

    def test_annual_leave_needs_a_year_of_service(self):
        start = self._next_monday()
        self._request(self.newcomer, start, start)
        self.assertEqual(Izin.query.count(), 0)
        # Other leave types do not use the annual balance.
        self._request(self.newcomer, start, start, tur='Mazeret İzni')
        self.assertEqual(Izin.query.count(), 1)

    def test_range_without_working_days_is_refused(self):
        saturday = self._next_monday() + timedelta(days=5)
        self._request(self.veteran, saturday, saturday + timedelta(days=1), tur='Mazeret İzni')
        self.assertEqual(Izin.query.count(), 0)

    # --- decisions --------------------------------------------------------
    def _leave(self, durum='Beklemede', days=4):
        start = self._next_monday()
        izin = Izin(personel_id=self.veteran.id, baslangic=start, bitis=start + timedelta(days=days),
                    tur='Yıllık İzin', durum=durum)
        db.session.add(izin)
        db.session.commit()
        return izin

    def _decide(self, izin, durum):
        self.client.post(f'/izin/durum/{izin.id}', data={'durum': durum})
        db.session.expire_all()
        return db.session.get(Izin, izin.id).durum

    def test_pending_leave_can_be_approved(self):
        self.assertEqual(self._decide(self._leave(), 'Onaylandı'), 'Onaylandı')

    def test_decided_leave_is_locked(self):
        izin = self._leave('Onaylandı')
        self.assertEqual(self._decide(izin, 'Reddedildi'), 'Onaylandı')
        self.assertEqual(self._decide(izin, 'Beklemede'), 'Onaylandı')
        rejected = Izin(personel_id=self.veteran.id, baslangic=date(2027, 3, 1), bitis=date(2027, 3, 1),
                        tur='Mazeret İzni', durum='Reddedildi')
        db.session.add(rejected)
        db.session.commit()
        self.assertEqual(self._decide(rejected, 'Onaylandı'), 'Reddedildi')

    def test_approval_over_balance_is_refused(self):
        izin = self._leave(days=40)
        self.assertEqual(self._decide(izin, 'Onaylandı'), 'Beklemede')
        self.assertEqual(self._decide(izin, 'Reddedildi'), 'Reddedildi')

    # --- screens ------------------------------------------------------------
    def test_calculation_endpoint(self):
        r = self.client.get(f'/izin/hesapla/{self.veteran.id}?baslangic=2026-12-31&bitis=2027-01-04&tur=Yıllık İzin')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data['is_gunu'], '2')
        self.assertEqual(data['takvim_gunu'], 5)
        self.assertEqual([t['ad'] for t in data['tatiller']], ['Yılbaşı'])
        self.assertTrue(data['yillik'])
        bad = self.client.get(f'/izin/hesapla/{self.veteran.id}?baslangic=2027-01-04&bitis=2027-01-01')
        self.assertEqual(bad.status_code, 400)

    def test_profile_shows_balance_card(self):
        r = self.client.get(f'/personel/{self.veteran.id}')
        self.assertEqual(r.status_code, 200)
        self.assertIn('Yıllık İzin Bakiyesi', r.get_data(as_text=True))
        r = self.client.get(f'/personel/{self.newcomer.id}')
        self.assertIn('bir yıllık kıdemle doğacak', r.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
